# Reviewer-flagged edges, fixed as part of the independent-review round:
#   - rename new_name length bound (same 120-char limit as create, so an
#     approved rename can never hit the column width and stuck pending)
#   - a merge proposal on an already-merged tag is refused at creation
#   - the proposals list requires an identity (no unauthenticated read)
import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from tests.conftest import create_proposal

EMPLOYEE = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-1"))
ADMIN = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-y"))
H_ADMIN = {"X-User-Id": ADMIN, "X-User-Role": "knowledge_admin"}


@pytest.fixture()
def db_engine():
    return create_engine(os.environ["DATABASE_URL"], future=True)


def _one_tag_id(engine):
    with engine.connect() as conn:
        return str(conn.execute(text("SELECT id FROM taxonomy_tag LIMIT 1")).scalar())


def test_rename_new_name_length_bound(client, db_engine):
    r1 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "标签B"})
    assert r1.status_code == 201
    approve = client.post(f"/taxonomy/proposals/{r1.json()['id']}/approve", headers=H_ADMIN)
    assert approve.status_code == 200
    tag_id = _one_tag_id(db_engine)
    too_long = "长" * 121
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="rename",
                           content={"target_tag_id": tag_id, "new_name": too_long})
    assert resp.status_code == 422
    assert "120" in resp.json()["detail"]


def test_rename_new_name_ok_at_limit(client, db_engine):
    r0 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "标签B2"})
    assert r0.status_code == 201
    a0 = client.post(f"/taxonomy/proposals/{r0.json()['id']}/approve", headers=H_ADMIN)
    assert a0.status_code == 200
    tag_id = _one_tag_id(db_engine)
    ok_name = "名" * 120
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="rename",
                           content={"target_tag_id": tag_id, "new_name": ok_name})
    assert resp.status_code == 201  # boundary accepted


def test_merge_source_already_merged_rejected_at_creation(client, db_engine):
    ids = []
    for name in ("标签C", "标签D"):
        r = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                            content={"name": name})
        assert r.status_code == 201
        a = client.post(f"/taxonomy/proposals/{r.json()['id']}/approve", headers=H_ADMIN)
        assert a.status_code == 200
    with db_engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id FROM taxonomy_tag ORDER BY created_at")).all()
    ids = [str(x[0]) for x in rows]
    src, dst = ids[0], ids[1]
    r2 = create_proposal(client, user=EMPLOYEE, proposal_type="merge",
                         content={"target_tag_id": src, "merge_into_tag_id": dst})
    assert r2.status_code == 201
    a2 = client.post(f"/taxonomy/proposals/{r2.json()['id']}/approve", headers=H_ADMIN)
    assert a2.status_code == 200
    # The source tag is merged now; a new merge proposal on it fails at creation.
    r3 = create_proposal(client, user=EMPLOYEE, proposal_type="merge",
                         content={"target_tag_id": src, "merge_into_tag_id": dst})
    assert r3.status_code == 422
    assert "already merged" in r3.json()["detail"]


def test_unauthenticated_list_rejected(client):
    resp = client.get("/taxonomy/proposals")
    assert resp.status_code == 422  # required X-User-Id header missing


def test_list_scoped_and_authenticated(client):
    r = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                        content={"name": "标签E"})
    assert r.status_code == 201
    resp = client.get("/taxonomy/proposals", headers={"X-User-Id": EMPLOYEE})
    assert resp.status_code == 200
    assert len(resp.json()) == 1
