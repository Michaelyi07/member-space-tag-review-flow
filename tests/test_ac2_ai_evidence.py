# AC2 (verbatim): AI 来源的提议缺少证据片段时创建失败（测试通过）
#
# Edges:
#   - source=ai with no evidence      -> 422
#   - source=ai with blank evidence   -> 422 (whitespace-only counts as missing)
#   - source=ai with real evidence    -> 201, evidence stored verbatim
#   - source=user without evidence    -> 201 (the ticket only mandates evidence
#     for AI-sourced proposals)
import uuid

from tests.conftest import create_proposal

EMPLOYEE = str(uuid.uuid5(uuid.NAMESPACE_URL, "employee-1"))
EVIDENCE = "客户座谈纪要第3段：会员多次提到需要按「认证体系」筛选供应商（虚构数据）"


def test_ai_proposal_without_evidence_fails(client):
    resp = create_proposal(client, user=EMPLOYEE, source="ai",
                           proposal_type="create", content={"name": "认证体系"})
    assert resp.status_code == 422
    assert "evidence" in resp.json()["detail"]


def test_ai_proposal_with_blank_evidence_fails(client):
    resp = create_proposal(client, user=EMPLOYEE, source="ai",
                           proposal_type="create", evidence="   \n\t ",
                           content={"name": "认证体系"})
    assert resp.status_code == 422


def test_ai_proposal_with_evidence_is_stored_verbatim(client):
    resp = create_proposal(client, user=EMPLOYEE, source="ai", evidence=EVIDENCE,
                           proposal_type="create", content={"name": "认证体系"})
    assert resp.status_code == 201
    row = resp.json()
    assert row["source"] == "ai"
    assert row["evidence"] == EVIDENCE  # verbatim, untouched
    assert row["status"] == "pending"


def test_user_proposal_without_evidence_is_allowed(client):
    resp = create_proposal(client, user=EMPLOYEE, source="user",
                           proposal_type="create", content={"name": "认证体系"})
    assert resp.status_code == 201
    assert resp.json()["evidence"] is None


def test_invalid_source_rejected(client):
    resp = create_proposal(client, user=EMPLOYEE, source="robot",
                           proposal_type="create", content={"name": "认证体系"})
    assert resp.status_code == 422
