# State-machine invariants beyond the three ACs:
#   1. approved / rejected are terminal — no review action can move them again
#   2. a concurrent double-approve is refused by the row lock (409), the winner
#      commits, the loser leaves no trace
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text

from tests.conftest import create_proposal

ADMIN_A = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-a"))
ADMIN_B = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-b"))
ADMIN_C = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-c"))
EMPLOYEE = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-1"))
H_ADMIN_B = {"X-User-Id": ADMIN_B, "X-User-Role": "knowledge_admin"}
H_ADMIN_C = {"X-User-Id": ADMIN_C, "X-User-Role": "knowledge_admin"}


@pytest.fixture()
def db_engine():
    import os
    return create_engine(os.environ["DATABASE_URL"], future=True)


def _make_pending(client):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                           content={"name": "行业报告库"})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_approved_is_terminal(client):
    pid = _make_pending(client)
    r = client.post(f"/taxonomy/proposals/{pid}/approve", headers=H_ADMIN_B)
    assert r.status_code == 200
    # Second approve -> 409, not a re-apply.
    r2 = client.post(f"/taxonomy/proposals/{pid}/approve", headers=H_ADMIN_C)
    assert r2.status_code == 409
    assert "terminal" in r2.json()["detail"]
    # Reject after approval -> 409 too (no transition out of approved).
    r3 = client.post(f"/taxonomy/proposals/{pid}/reject",
                     json={"reason": "late reject"}, headers=H_ADMIN_C)
    assert r3.status_code == 409
    # Only one tag exists (the apply ran exactly once).
    rows = client.get("/taxonomy/proposals", headers=H_ADMIN_B).json()
    assert len(rows) == 1


def test_rejected_is_terminal(client):
    pid = _make_pending(client)
    r = client.post(f"/taxonomy/proposals/{pid}/reject",
                    json={"reason": "out of scope"}, headers=H_ADMIN_B)
    assert r.status_code == 200
    r2 = client.post(f"/taxonomy/proposals/{pid}/approve", headers=H_ADMIN_C)
    assert r2.status_code == 409
    # The rejection reason survives; no re-decision happened.
    rows = client.get("/taxonomy/proposals", headers=H_ADMIN_B).json()
    assert rows[0]["status"] == "rejected"
    assert rows[0]["reason"] == "out of scope"


def test_race_double_approve_row_lock(client, db_engine):
    """Hold the row lock in a separate transaction, then attempt approve.

    The service selects the proposal FOR UPDATE NOWAIT, so the second reviewer
    is refused with 409 instead of queueing behind the lock holder — the
    refusal must happen before any state change.
    """
    pid = _make_pending(client)
    engine = db_engine

    # An external transaction takes the row lock and holds it open.
    conn = engine.connect()
    tx = conn.begin()
    conn.execute(
        text("SELECT id FROM taxonomy_proposal WHERE id = :i FOR UPDATE NOWAIT"),
        {"i": pid},
    )
    try:
        r = client.post(f"/taxonomy/proposals/{pid}/approve", headers=H_ADMIN_B)
        assert r.status_code == 409
        # The loser's failed attempt left the proposal untouched.
        with engine.connect() as check:
            status = check.execute(
                text("SELECT status FROM taxonomy_proposal WHERE id = :i"), {"i": pid}
            ).scalar()
        assert status == "pending"
    finally:
        tx.rollback()
        conn.close()

    # After the lock holder releases, review proceeds normally.
    r = client.post(f"/taxonomy/proposals/{pid}/approve", headers=H_ADMIN_B)
    assert r.status_code == 200
    assert r.json()["status"] == "approved"


def test_race_double_approve_two_admins_serialized_by_lock(client, db_engine):
    """True concurrent double-approve via two threads: exactly one wins, the
    other is refused; the tag is created exactly once."""
    pid = _make_pending(client)
    results = {}

    def attempt(headers):
        r = client.post(f"/taxonomy/proposals/{pid}/approve", headers=headers)
        results[headers["X-User-Id"]] = r.status_code

    t1 = threading.Thread(target=attempt, args=(H_ADMIN_B,))
    t2 = threading.Thread(target=attempt, args=(H_ADMIN_C,))
    t1.start(); t2.start(); t1.join(); t2.join()

    codes = sorted(results.values())
    # Exactly one winner: the loser hits either the row lock or the terminal
    # guard - both are 409. [200, 200] is impossible.
    assert codes == [200, 409]
    # Exactly one tag row regardless of interleaving.
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM taxonomy_tag")).scalar()
        assert n == 1
    rows = client.get("/taxonomy/proposals", headers=H_ADMIN_B).json()
    assert rows[0]["status"] == "approved"
