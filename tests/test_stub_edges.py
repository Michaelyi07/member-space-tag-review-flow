# IAM stub edges and tag-service stub edge cases (integration points per README).
import uuid

from tests.conftest import create_proposal

EMPLOYEE = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-1"))
ADMIN = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-x"))
H_ADMIN = {"X-User-Id": ADMIN, "X-User-Role": "knowledge_admin"}


def test_missing_identity_header_rejected(client):
    resp = client.post(
        "/taxonomy/proposals",
        json={"proposal_type": "create", "source": "user", "content": {"name": "x"}},
    )
    assert resp.status_code == 422  # FastAPI: required header missing


def test_invalid_uuid_identity_rejected(client):
    resp = client.post(
        "/taxonomy/proposals",
        json={"proposal_type": "create", "source": "user", "content": {"name": "x"}},
        headers={"X-User-Id": "not-a-uuid", "X-User-Role": "user"},
    )
    assert resp.status_code == 401


def test_rename_missing_target_tag_rejected(client):
    missing = uuid.uuid4()
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="rename",
                           content={"target_tag_id": str(missing), "new_name": "新名"})
    assert resp.status_code == 422
    assert "does not exist" in resp.json()["detail"]


def test_merge_missing_target_tag_rejected(client):
    missing = uuid.uuid4()
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="merge",
                           content={"target_tag_id": str(missing),
                                    "merge_into_tag_id": str(uuid.uuid4())})
    assert resp.status_code == 422


def test_self_merge_rejected(client):
    r1 = create_proposal(client, user=EMPLOYEE, proposal_type="create",
                         content={"name": "标签A"})
    client.post(f"/taxonomy/proposals/{r1.json()['id']}/approve", headers=H_ADMIN)
    import os
    from sqlalchemy import create_engine, text
    engine = create_engine(os.environ["DATABASE_URL"], future=True)
    with engine.connect() as conn:
        tag_id = str(conn.execute(text("SELECT id FROM taxonomy_tag LIMIT 1")).scalar())
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="merge",
                           content={"target_tag_id": tag_id, "merge_into_tag_id": tag_id})
    assert resp.status_code == 422
    assert "itself" in resp.json()["detail"]


def test_invalid_proposal_type_rejected(client):
    resp = create_proposal(client, user=EMPLOYEE, proposal_type="delete",
                           content={"name": "x"})
    assert resp.status_code == 422
    assert "proposal_type" in resp.json()["detail"]
