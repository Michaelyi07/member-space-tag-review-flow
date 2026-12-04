# Proposal state machine service.
#
# State machine (ticket vocabulary, verbatim):
#   pending -> approved   (terminal; applies the tag change atomically)
#   pending -> rejected   (terminal; stores the mandatory reason, tag untouched)
#   approved / rejected have NO outgoing transitions.
#
# Concurrency: approve/reject take a row lock (SELECT ... FOR UPDATE NOWAIT) on
# the proposal row. A second reviewer racing on the same pending proposal gets
# 409 instead of silently serializing behind the first. The winner commits the
# terminal transition inside its transaction; the loser is refused.
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError

from .errors import Conflict, Forbidden, NotFound, UnprocessableEntity
from .models import PROPOSAL_SOURCES, PROPOSAL_TYPES, TaxonomyProposal, utcnow
from . import tag_service


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def create_proposal(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    proposer_id: uuid.UUID,
    proposal_type: str,
    source: str,
    evidence: str | None,
    content: dict | None,
) -> TaxonomyProposal:
    if proposal_type not in PROPOSAL_TYPES:
        raise UnprocessableEntity(
            "proposal_type must be one of: create (新标签), rename (改名), merge (合并)"
        )
    if source not in PROPOSAL_SOURCES:
        raise UnprocessableEntity("source must be 'user' or 'ai'")
    # Order rule: AI-sourced proposals MUST carry an evidence snippet. Blank
    # (whitespace-only) evidence counts as missing. Nothing enters the review
    # queue unverified.
    if source == "ai" and _blank(evidence):
        raise UnprocessableEntity("AI-sourced proposals require a non-empty evidence snippet")
    # User-sourced proposals MAY omit evidence (per ticket wording).

    target_tag_id = None
    merge_into_tag_id = None
    if proposal_type == "create":
        if _blank((content or {}).get("name")):
            raise UnprocessableEntity("create proposals require content.name")
        if not isinstance(content["name"], str) or len(content["name"]) > 120:
            raise UnprocessableEntity("content.name must be a string of at most 120 characters")
    elif proposal_type == "rename":
        target_tag_id = _parse_uuid((content or {}).get("target_tag_id"), "content.target_tag_id")
        new_name = (content or {}).get("new_name")
        if _blank(new_name):
            raise UnprocessableEntity("rename proposals require content.new_name")
        # Same length bound as create, so an approved rename can never hit the
        # column width and leave the proposal stuck pending.
        if not isinstance(new_name, str) or len(new_name) > 120:
            raise UnprocessableEntity("content.new_name must be a string of at most 120 characters")
        tag = tag_service.get_tag(session, target_tag_id)
        if tag is None:
            raise UnprocessableEntity("rename target tag does not exist")
        if tag.status == "merged":
            raise UnprocessableEntity("rename target tag is already merged")
    elif proposal_type == "merge":
        target_tag_id = _parse_uuid((content or {}).get("target_tag_id"), "content.target_tag_id")
        merge_into_tag_id = _parse_uuid((content or {}).get("merge_into_tag_id"),
                                        "content.merge_into_tag_id")
        tag = tag_service.get_tag(session, target_tag_id)
        if tag is None:
            raise UnprocessableEntity("merge source tag does not exist")
        if tag.status == "merged":
            raise UnprocessableEntity("merge source tag is already merged")
        if tag_service.get_tag(session, merge_into_tag_id) is None:
            raise UnprocessableEntity("merge target tag does not exist")
        if target_tag_id == merge_into_tag_id:
            raise UnprocessableEntity("cannot merge a tag into itself")

    proposal = TaxonomyProposal(
        org_id=org_id,
        site_id=site_id,
        created_by=proposer_id,
        proposal_type=proposal_type,
        content=content or {},
        source=source,
        evidence=evidence,
        status="pending",
        target_tag_id=target_tag_id,
        merge_into_tag_id=merge_into_tag_id,
    )
    session.add(proposal)
    session.flush()
    return proposal


def _parse_uuid(value, field: str) -> uuid.UUID:
    if value is None:
        raise UnprocessableEntity(f"{field} is required")
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError):
        raise UnprocessableEntity(f"{field} must be a UUID")


def _lock_pending(session: Session, proposal_id: uuid.UUID) -> TaxonomyProposal:
    """Load the proposal with a row lock (NOWAIT). Raises on races/missing rows."""
    stmt = (
        select(TaxonomyProposal)
        .where(TaxonomyProposal.id == proposal_id, TaxonomyProposal.deleted_at.is_(None))
        .with_for_update(nowait=True)
    )
    try:
        proposal = session.execute(stmt).scalar_one_or_none()
    except DBAPIError as exc:
        # Another transaction holds the row lock: concurrent review attempt.
        raise Conflict("this proposal is being reviewed by another transaction") from exc
    if proposal is None:
        raise NotFound("proposal not found")
    # Terminal-state invariant: approved / rejected have no outgoing edges.
    if proposal.status != "pending":
        raise Conflict(
            f"proposal is {proposal.status} and can no longer be reviewed (terminal state)"
        )
    return proposal


def approve(session: Session, *, proposal_id: uuid.UUID, reviewer: dict) -> TaxonomyProposal:
    reviewer_id: uuid.UUID = reviewer["user_id"]
    proposal = _lock_pending(session, proposal_id)
    # Separation of duties: compare IDENTITY (user id), not role. Even the
    # knowledge administrator cannot review a proposal they proposed themselves
    # under the same identity — checked AFTER the lock but BEFORE any state
    # change, so the refusal leaves no trace on the row.
    if proposal.created_by == reviewer_id:
        raise Forbidden("the proposer cannot review their own proposal")
    _apply(session, proposal=proposal, reviewer_id=reviewer_id)
    proposal.status = "approved"
    proposal.decided_by = reviewer_id
    proposal.decided_at = utcnow()
    session.flush()
    return proposal


def _apply(session: Session, *, proposal: TaxonomyProposal, reviewer_id: uuid.UUID) -> None:
    """Apply the proposal's change to taxonomy_tag inside the caller's transaction."""
    content = proposal.content or {}
    if proposal.proposal_type == "create":
        tag_service.create_tag(
            session,
            org_id=proposal.org_id,
            site_id=proposal.site_id,
            actor=reviewer_id,
            name=content["name"],
        )
    elif proposal.proposal_type == "rename":
        tag = tag_service.get_tag(session, proposal.target_tag_id)
        if tag is None:
            raise UnprocessableEntity("rename target tag does not exist")
        tag_service.rename_tag(session, actor=reviewer_id, tag=tag, new_name=content["new_name"])
    elif proposal.proposal_type == "merge":
        tag = tag_service.get_tag(session, proposal.target_tag_id)
        if tag is None:
            raise UnprocessableEntity("merge source tag does not exist")
        tag_service.merge_tag(
            session, actor=reviewer_id, tag=tag, merge_into_id=proposal.merge_into_tag_id
        )


def reject(
    session: Session, *, proposal_id: uuid.UUID, reviewer: dict, reason: str
) -> TaxonomyProposal:
    if _blank(reason):
        raise UnprocessableEntity("a rejection reason is required")
    reviewer_id: uuid.UUID = reviewer["user_id"]
    proposal = _lock_pending(session, proposal_id)
    if proposal.created_by == reviewer_id:
        raise Forbidden("the proposer cannot review their own proposal")
    proposal.status = "rejected"
    proposal.reason = reason.strip()
    proposal.decided_by = reviewer_id
    proposal.decided_at = utcnow()
    session.flush()
    # The tag is deliberately untouched on rejection.
    return proposal


def list_proposals(session: Session, *, status: str | None = None,
                   org_id: uuid.UUID | None = None) -> list[TaxonomyProposal]:
    stmt = select(TaxonomyProposal).where(TaxonomyProposal.deleted_at.is_(None))
    if org_id is not None:
        stmt = stmt.where(TaxonomyProposal.org_id == org_id)
    if status is not None:
        if status not in ("pending", "approved", "rejected"):
            raise UnprocessableEntity("status filter must be pending/approved/rejected")
        stmt = stmt.where(TaxonomyProposal.status == status)
    return list(session.execute(stmt.order_by(TaxonomyProposal.created_at)).scalars())
