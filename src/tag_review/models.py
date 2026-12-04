# ORM models for the tag review workflow ticket.
#
# Status vocabularies use the exact literals from the ticket text:
#   - taxonomy_proposal.status: pending / approved / rejected
#   - taxonomy_proposal.source: user / ai
#   - taxonomy_tag.status:      draft / pending_review / active / deprecated / merged
#     (same vocabulary as the sibling Dictionary & Tag Center data-model ticket)
#
# Convention columns on every business table: id (UUID), org_id, site_id,
# created_at, created_by, updated_at, deleted_at (soft delete).
#
# NOTE on cross-ticket foreign keys: proposal.target_tag_id / merge_into_tag_id are
# plain UUIDs WITHOUT database-level FK constraints. The sibling ticket owns the
# canonical taxonomy_tag migration; FK-free columns keep the two migrations
# independently reversible on an integrated database. Referential integrity is
# enforced in the service layer (a proposal that references a missing tag is
# rejected at creation time with 422).
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

PROPOSAL_STATUSES = ("pending", "approved", "rejected")
PROPOSAL_SOURCES = ("user", "ai")
PROPOSAL_TYPES = ("create", "rename", "merge")  # ticket wording: 新标签 / 改名 / 合并
TAG_STATUSES = ("draft", "pending_review", "active", "deprecated", "merged")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ConventionMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), primary_key=True, server_default=func.gen_random_uuid()
    )
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaxonomyTag(ConventionMixin, Base):
    """Minimal in-repo shape of the tag row this ticket touches.

    The canonical table belongs to the sibling data-model ticket (S2-TAX-001);
    this stub reproduces only the columns the review workflow reads/writes and
    is created by this ticket's migration ONLY when the sibling migration has
    not already created it (see migrations/versions/0001). Integration point
    documented in README.
    """

    __tablename__ = "taxonomy_tag"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
            name="ck_taxonomy_tag_status",
        ),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)


class TaxonomyTagHistory(ConventionMixin, Base):
    """Append-only audit rows written through the (stubbed) audit SDK on apply."""

    __tablename__ = "taxonomy_tag_history"

    tag_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class TaxonomyProposal(ConventionMixin, Base):
    __tablename__ = "taxonomy_proposal"
    __table_args__ = (
        CheckConstraint(
            "proposal_type IN ('create', 'rename', 'merge')", name="ck_taxonomy_proposal_type"
        ),
        CheckConstraint("source IN ('user', 'ai')", name="ck_taxonomy_proposal_source"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name="ck_taxonomy_proposal_status"
        ),
    )

    proposal_type: Mapped[str] = mapped_column(String(20), nullable=False)
    # Structured payload of the proposal (per type), kept verbatim as submitted.
    content: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    # Evidence snippet; mandatory for source='ai' (enforced in the service AND
    # the API boundary), optional for source='user'. Stored verbatim.
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pending")
    # Review outcome.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Structured references used by apply-on-approve (no DB-level FK, see module note).
    target_tag_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    merge_into_tag_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)


Index("ix_taxonomy_proposal_status", TaxonomyProposal.status)
