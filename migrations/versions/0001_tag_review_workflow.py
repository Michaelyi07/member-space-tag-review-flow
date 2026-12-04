"""tag review workflow tables

Revision ID: 0001
Revises:
Create Date: 2026-12-04

Creates:
- taxonomy_proposal (owned by this ticket)
- taxonomy_tag / taxonomy_tag_history ONLY when they do not exist yet: the
  canonical tables belong to the sibling data-model ticket; on an integrated
  database that ticket's migration runs first and this migration must not
  touch them. On a fresh database (this ticket alone) they are created so the
  workflow is runnable end to end.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

CONVENTION_COLUMNS = [
    sa.Column("org_id", sa.Uuid(), nullable=False),
    sa.Column("site_id", sa.Uuid(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column("created_by", sa.Uuid(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
]


def _has_table(conn, name: str) -> bool:
    return sa.inspect(conn).has_table(name)


def _has_index(conn, table: str, index: str) -> bool:
    return index in {i["name"] for i in sa.inspect(conn).get_indexes(table)}


def _tables_referencing(conn, table_name: str) -> list[str]:
    """Names of tables (other than table_name) holding FKs to table_name."""
    refs = []
    insp = sa.inspect(conn)
    for t in insp.get_table_names():
        if t == table_name:
            continue
        for fk in insp.get_foreign_keys(t):
            if fk.get("referred_table") == table_name:
                refs.append(t)
    return refs


def upgrade() -> None:
    conn = op.get_bind()
    # Ownership marker: records whether THIS migration created the guarded
    # sibling tables, so downgrade can distinguish "fresh database, they are
    # mine to remove" from "integrated database, the sibling migration owns
    # them". A plain FK-reference check cannot make that distinction.
    op.create_table(
        "_tag_review_migration_meta",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", sa.Boolean(), nullable=False),
    )
    created_guarded = not _has_table(conn, "taxonomy_tag")
    op.bulk_insert(
        sa.table("_tag_review_migration_meta",
                 sa.column("key", sa.String),
                 sa.column("value", sa.Boolean)),
        [{"key": "created_guarded_tables", "value": created_guarded}],
    )
    if not _has_table(conn, "taxonomy_tag"):
        op.create_table(
            "taxonomy_tag",
            sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.func.gen_random_uuid()),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column("merged_into_id", sa.Uuid(), nullable=True),
            *CONVENTION_COLUMNS,
            sa.CheckConstraint(
                "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
                name="ck_taxonomy_tag_status",
            ),
        )
        op.create_index("ix_taxonomy_tag_org_id", "taxonomy_tag", ["org_id"])
        op.create_index("ix_taxonomy_tag_site_id", "taxonomy_tag", ["site_id"])
    if not _has_table(conn, "taxonomy_tag_history"):
        op.create_table(
            "taxonomy_tag_history",
            sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.func.gen_random_uuid()),
            sa.Column("tag_id", sa.Uuid(), nullable=False),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("payload", JSONB, nullable=True),
            *CONVENTION_COLUMNS,
        )
        op.create_index("ix_taxonomy_tag_history_tag_id", "taxonomy_tag_history", ["tag_id"])
    if not _has_table(conn, "taxonomy_proposal"):
        op.create_table(
            "taxonomy_proposal",
            sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.func.gen_random_uuid()),
            sa.Column("proposal_type", sa.String(20), nullable=False),
            sa.Column("content", JSONB, nullable=True),
            sa.Column("source", sa.String(10), nullable=False),
            sa.Column("evidence", sa.Text(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("decided_by", sa.Uuid(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("target_tag_id", sa.Uuid(), nullable=True),
            sa.Column("merge_into_tag_id", sa.Uuid(), nullable=True),
            *CONVENTION_COLUMNS,
            sa.CheckConstraint(
                "proposal_type IN ('create', 'rename', 'merge')",
                name="ck_taxonomy_proposal_type",
            ),
            sa.CheckConstraint("source IN ('user', 'ai')", name="ck_taxonomy_proposal_source"),
            sa.CheckConstraint(
                "status IN ('pending', 'approved', 'rejected')",
                name="ck_taxonomy_proposal_status",
            ),
        )
        op.create_index("ix_taxonomy_proposal_status", "taxonomy_proposal", ["status"])
        op.create_index("ix_taxonomy_proposal_org_id", "taxonomy_proposal", ["org_id"])
        op.create_index("ix_taxonomy_proposal_site_id", "taxonomy_proposal", ["site_id"])


def downgrade() -> None:
    conn = op.get_bind()
    op.drop_index("ix_taxonomy_proposal_status", table_name="taxonomy_proposal")
    op.drop_index("ix_taxonomy_proposal_org_id", table_name="taxonomy_proposal")
    op.drop_index("ix_taxonomy_proposal_site_id", table_name="taxonomy_proposal")
    op.drop_table("taxonomy_proposal")
    # The guarded tables are dropped ONLY when this migration created them
    # (ownership marker) AND nothing else references them (mirrors the sibling
    # ticket's downgrade-safety rule). On an integrated database where the
    # sibling migration owns them, they are left alone — including their
    # indexes, which this migration may never have created.
    marker_rows = None
    if _has_table(conn, "_tag_review_migration_meta"):
        marker_rows = conn.execute(
            sa.text("SELECT value FROM _tag_review_migration_meta"
                    " WHERE key = 'created_guarded_tables'")
        ).scalar()
    if marker_rows and _has_table(conn, "taxonomy_tag") and _has_table(conn, "taxonomy_tag_history"):
        refs = _tables_referencing(conn, "taxonomy_tag") + _tables_referencing(
            conn, "taxonomy_tag_history"
        )
        if not refs:
            if _has_index(conn, "taxonomy_tag_history", "ix_taxonomy_tag_history_tag_id"):
                op.drop_index("ix_taxonomy_tag_history_tag_id", table_name="taxonomy_tag_history")
            op.drop_table("taxonomy_tag_history")
            if _has_index(conn, "taxonomy_tag", "ix_taxonomy_tag_org_id"):
                op.drop_index("ix_taxonomy_tag_org_id", table_name="taxonomy_tag")
            if _has_index(conn, "taxonomy_tag", "ix_taxonomy_tag_site_id"):
                op.drop_index("ix_taxonomy_tag_site_id", table_name="taxonomy_tag")
            op.drop_table("taxonomy_tag")
    if _has_table(conn, "_tag_review_migration_meta"):
        op.drop_table("_tag_review_migration_meta")
