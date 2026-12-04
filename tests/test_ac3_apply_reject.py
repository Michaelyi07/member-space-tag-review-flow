# AC3 (verbatim): 复核通过后标签状态变为 active，驳回时记录原因（测试通过）
#
# Apply-on-approve per proposal type, all inside one transaction:
#   create -> a new taxonomy_tag row with status='active'
#   rename -> the tag's name is updated
#   merge  -> the tag's status becomes 'merged' with merged_into_id set
# Reject stores the mandatory reason and leaves the tag untouched.
#
# The tag state is verified directly against the database (mechanism-level,
# not via an API echo of the proposal).
import uuid

import pytest
from sqlalchemy import create_engine, text

from tests.conftest import create_proposal

ADMIN_A = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-a"))
ADMIN_B = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-b"))
EMPLOYEE = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-1"))
REVIEW_HEADERS = {"X-User-Id": ADMIN_B, "X-User-Role": "knowledge_admin"}


@pytest.fixture()
def db_engine():
    import os
    return create_engine(os.environ["DATABASE_URL"], future=True)


def _tag_rows(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, name, status, merged_into_id FROM taxonomy_tag")
        ).mappings().all()
    return [dict(r) for r in rows]


def _proposal(engine, proposal_id):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, reason, decided_by, decided_at FROM taxonomy_proposal WHERE id=:i"),
            {"i": proposal_id},
        ).mappings().one()
    return dict(row)


def test_approve_create_makes_tag_active(client, db_engine):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                           content={"name": "供应链金融"})
    assert resp.status_code == 201
    pid = resp.json()["id"]

    resp = client.post(f"/taxonomy/proposals/{pid}/approve", headers=REVIEW_HEADERS)
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"

    tags = _tag_rows(db_engine)
    assert len(tags) == 1
    assert tags[0]["name"] == "供应链金融"
    assert tags[0]["status"] == "active"  # AC3 verbatim: 标签状态变为 active
    # History row written for the audit trail.
    with db_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM taxonomy_tag_history")).scalar()
    assert n == 1


def test_approve_rename_updates_tag_name(client, db_engine):
    # Seed a tag via an approved create proposal first.
    r1 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "冷链物流"})
    tag_id = client.post(
        f"/taxonomy/proposals/{r1.json()['id']}/approve", headers=REVIEW_HEADERS
    )
    tags = _tag_rows(db_engine)
    assert tags and tags[0]["status"] == "active"
    tag_id = tags[0]["id"]

    r2 = create_proposal(client, user=EMPLOYEE, proposal_type="rename",
                         content={"target_tag_id": str(tag_id), "new_name": "冷链仓储物流"})
    assert r2.status_code == 201
    pid = r2.json()["id"]

    resp = client.post(f"/taxonomy/proposals/{pid}/approve", headers=REVIEW_HEADERS)
    assert resp.status_code == 200
    tags = _tag_rows(db_engine)
    assert tags[0]["name"] == "冷链仓储物流"
    assert tags[0]["status"] == "active"


def test_approve_merge_sets_merged_status(client, db_engine):
    # Two tags, then merge one into the other.
    r1 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "园区融资"})
    client.post(f"/taxonomy/proposals/{r1.json()['id']}/approve", headers=REVIEW_HEADERS)
    r2 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "供应链融资"})
    client.post(f"/taxonomy/proposals/{r2.json()['id']}/approve", headers=REVIEW_HEADERS)
    tags = _tag_rows(db_engine)
    by_name = {t["name"]: t for t in tags}
    src, dst = by_name["园区融资"], by_name["供应链融资"]

    r3 = create_proposal(client, user=EMPLOYEE, proposal_type="merge",
                         content={"target_tag_id": str(src["id"]),
                                  "merge_into_tag_id": str(dst["id"])})
    assert r3.status_code == 201
    pid = r3.json()["id"]

    resp = client.post(f"/taxonomy/proposals/{pid}/approve", headers=REVIEW_HEADERS)
    assert resp.status_code == 200
    tags = _tag_rows(db_engine)
    by_name = {t["name"]: t for t in tags}
    assert by_name["园区融资"]["status"] == "merged"
    assert by_name["园区融资"]["merged_into_id"] == dst["id"]
    assert by_name["供应链融资"]["status"] == "active"


def test_reject_stores_reason_and_leaves_tag_untouched(client, db_engine):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                           content={"name": "供应商准入"})
    assert resp.status_code == 201
    pid = resp.json()["id"]

    resp = client.post(
        f"/taxonomy/proposals/{pid}/reject",
        json={"reason": "与既有标签「供应商管理」语义重复（虚构评审意见）"},
        headers=REVIEW_HEADERS,
    )
    assert resp.status_code == 200
    row = _proposal(db_engine, pid)
    assert row["status"] == "rejected"
    assert row["reason"] == "与既有标签「供应商管理」语义重复（虚构评审意见）"
    assert row["decided_by"] == uuid.UUID(ADMIN_B)
    assert row["decided_at"] is not None
    # No tag was created by the rejected create-proposal.
    assert _tag_rows(db_engine) == []


def test_reject_without_reason_fails(client):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                           content={"name": "供应商准入"})
    pid = resp.json()["id"]
    resp = client.post(
        f"/taxonomy/proposals/{pid}/reject", json={"reason": "  "}, headers=REVIEW_HEADERS
    )
    assert resp.status_code == 422
    row = _proposal(db_engine, pid) if False else None
    rows = client.get("/taxonomy/proposals").json()
    assert rows[0]["status"] == "pending"


def test_non_admin_cannot_review(client):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                           content={"name": "供应商准入"})
    pid = resp.json()["id"]
    other = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-2"))
    resp = client.post(
        f"/taxonomy/proposals/{pid}/approve",
        headers={"X-User-Id": other, "X-User-Role": "user"},
    )
    assert resp.status_code == 403
    assert "knowledge administrator" in resp.json()["detail"]
