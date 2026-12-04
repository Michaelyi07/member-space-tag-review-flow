# FastAPI application: tag review workflow endpoints.
#
# Endpoints (all under /taxonomy/proposals):
#   POST /                          create a proposal (user or ai sourced)
#   GET  /                          list proposals, optional ?status= filter
#   POST /{id}/approve              knowledge administrator approves -> applies the change
#   POST /{id}/reject               knowledge administrator rejects -> mandatory reason stored
#
# Error mapping: service-layer AppError subclasses carry their HTTP status
# (403 self-review / non-admin, 409 terminal-or-race, 422 validation, 404
# missing); the boundary translates them to HTTPException and rolls back the
# session so refused reviews leave no state change.
import uuid

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy.orm import Session

from . import service
from .db import get_session
from .errors import AppError
from .iam import get_current_user, require_knowledge_admin
from .schemas import ProposalCreate, ProposalOut, RejectRequest

app = FastAPI(
    title="Dictionary & Tag Center: Tag Review Workflow",
    description=(
        "Proposal / review / activation state machine for taxonomy tags. "
        "Identity comes from the S2-IAM stub (see README integration points)."
    ),
)


def _run(session: Session, fn, *args, **kwargs):
    """Run a service action: map AppError -> HTTP, rollback on any failure."""
    try:
        result = fn(session, *args, **kwargs)
        session.commit()
    except AppError as exc:
        session.rollback()
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception:
        session.rollback()
        raise
    session.refresh(result)
    return ProposalOut.model_validate(result)


@app.post("/taxonomy/proposals", response_model=ProposalOut, status_code=201)
def create_proposal(
    body: ProposalCreate,
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProposalOut:
    # org/site scope is fixed in the stub and comes from S2-IAM at integration
    # time; see README integration points.
    return _run(
        session,
        service.create_proposal,
        org_id=uuid.UUID(int=1),
        site_id=uuid.UUID(int=1),
        proposer_id=user["user_id"],
        proposal_type=body.proposal_type,
        source=body.source,
        evidence=body.evidence,
        content=body.content,
    )


@app.get("/taxonomy/proposals", response_model=list[ProposalOut])
def list_proposals(
    status: str | None = Query(default=None),
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[ProposalOut]:
    # Authenticated + org-scoped: a caller only sees proposals of their own
    # org (the stub pins org to the caller's fixed scope; S2-IAM supplies the
    # real data scope at integration time).
    try:
        proposals = service.list_proposals(
            session, status=status, org_id=user["org_id"]
        )
    except AppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    return [ProposalOut.model_validate(p) for p in proposals]


@app.post("/taxonomy/proposals/{proposal_id}/approve", response_model=ProposalOut)
def approve_proposal(
    proposal_id: uuid.UUID,
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProposalOut:
    # IAM stub chain: resolve identity first, then require the knowledge-admin
    # role (403 for non-admins), then the service enforces the self-review and
    # terminal/race guards.
    require_knowledge_admin(user)
    return _run(session, service.approve, proposal_id=proposal_id, reviewer=user)


@app.post("/taxonomy/proposals/{proposal_id}/reject", response_model=ProposalOut)
def reject_proposal(
    proposal_id: uuid.UUID,
    body: RejectRequest,
    user: dict = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProposalOut:
    require_knowledge_admin(user)
    return _run(
        session, service.reject, proposal_id=proposal_id, reviewer=user, reason=body.reason
    )
