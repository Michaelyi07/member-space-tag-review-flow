# IAM stub (S2-IAM integration point).
#
# The ticket depends on S2-IAM for identity, role and data scope. Until that
# ticket lands, identity comes from request headers and is trusted as-is:
#   X-User-Id:  UUID of the acting user
#   X-User-Role: role literal; this ticket only recognizes "knowledge_admin"
#               (order wording: 知识管理员) — the exact literal at integration
#               time is whatever S2-IAM defines, and only this stub needs to
#               change.
#
# REVIEWERS_COMPARE_IDENTITY: the self-review guard compares user IDs, not
# roles. A user who proposed under ANY identity cannot approve that proposal
# under the same identity; role elevation does not bypass the guard.
import uuid

from fastapi import Header, HTTPException, status


def get_current_user(
    x_user_id: str = Header(...),
    x_user_role: str = Header(default="user"),
) -> dict:
    try:
        user_id = uuid.UUID(x_user_id)
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid X-User-Id header"
        )
    # Data scope is fixed in the stub and comes from S2-IAM at integration time.
    return {"user_id": user_id, "role": x_user_role, "org_id": uuid.UUID(int=1)}


def require_knowledge_admin(user: dict = None) -> dict:
    if user is None:
        raise HTTPException(status_code=401, detail="missing identity")
    if user.get("role") != "knowledge_admin":
        raise HTTPException(
            status_code=403,
            detail="only a knowledge administrator (知识管理员) may review proposals",
        )
    return user
