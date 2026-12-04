# AC1 (verbatim): 提议人复核自己的提议返回 403（测试通过）
#
# The guard compares IDENTITY (user id), not role. Covered edges:
#   - the knowledge administrator who proposed cannot approve their own proposal
#     (403 even with the right role)
#   - the same admin identity cannot reject their own proposal either
#   - a different knowledge administrator CAN approve (403 is specific to
#     self-review, not a blanket RBAC failure)
import uuid

from tests.conftest import create_proposal

ADMIN_A = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-a"))
ADMIN_B = str(uuid.uuid5(uuid.NAMESPACE_URL, "admin-b"))


def test_admin_cannot_approve_own_proposal(client):
    resp = create_proposal(client, user=ADMIN_A, proposal_type="create",
                           content={"name": "供应商准入"})
    assert resp.status_code == 201
    proposal_id = resp.json()["id"]

    resp = client.post(
        f"/taxonomy/proposals/{proposal_id}/approve",
        headers={"X-User-Id": ADMIN_A, "X-User-Role": "knowledge_admin"},
    )
    assert resp.status_code == 403, resp.text
    assert "own proposal" in resp.json()["detail"]
    # The refusal leaves no state change: still pending, nothing applied.
    row = client.get("/taxonomy/proposals", headers={"X-User-Id": ADMIN_A}).json()[0]
    assert row["status"] == "pending"
    assert row["decided_by"] is None


def test_admin_cannot_reject_own_proposal(client):
    resp = create_proposal(client, user=ADMIN_A, proposal_type="create",
                           content={"name": "供应商准入"})
    assert resp.status_code == 201
    proposal_id = resp.json()["id"]

    resp = client.post(
        f"/taxonomy/proposals/{proposal_id}/reject",
        json={"reason": "duplicate"},
        headers={"X-User-Id": ADMIN_A, "X-User-Role": "knowledge_admin"},
    )
    assert resp.status_code == 403
    row = client.get("/taxonomy/proposals", headers={"X-User-Id": ADMIN_A}).json()[0]
    assert row["status"] == "pending"


def test_other_admin_can_approve(client):
    resp = create_proposal(client, user=ADMIN_A, proposal_type="create",
                           content={"name": "供应商准入"})
    assert resp.status_code == 201
    proposal_id = resp.json()["id"]

    resp = client.post(
        f"/taxonomy/proposals/{proposal_id}/approve",
        headers={"X-User-Id": ADMIN_B, "X-User-Role": "knowledge_admin"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"
