# Migration reversibility on a fresh database: alembic upgrade head then
# downgrade base must leave nothing behind (runnable because this ticket's
# migration owns guarded creation/drop of the sibling tables).
import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text


def _table_names(engine):
    with engine.connect() as conn:
        return set(conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'"
        )).scalars())


def test_upgrade_creates_all_tables_and_downgrade_removes_them(engine):
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    # The session fixture leaves the DB at head; take it to base first.
    command.downgrade(cfg, "base")
    assert "taxonomy_proposal" not in _table_names(engine)

    command.upgrade(cfg, "head")
    tables = _table_names(engine)
    assert {"taxonomy_proposal", "taxonomy_tag", "taxonomy_tag_history"} <= tables

    # alembic_version itself remains; the three business tables must be gone.
    command.downgrade(cfg, "base")
    tables = _table_names(engine)
    assert "taxonomy_proposal" not in tables
    assert "taxonomy_tag" not in tables
    assert "taxonomy_tag_history" not in tables
    assert "_tag_review_migration_meta" not in tables

    # Restore head for the rest of the suite.
    command.upgrade(cfg, "head")


def test_migration_is_idempotent_against_sibling_tables(engine):
    """Simulate an integrated database: taxonomy_tag already exists from the
    sibling ticket -> this migration must NOT recreate or drop it."""
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.downgrade(cfg, "base")
    # Pre-create the sibling-owned table (as the sibling migration would have).
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE taxonomy_tag ("
            " id uuid PRIMARY KEY DEFAULT gen_random_uuid(),"
            " name varchar(120) NOT NULL,"
            " status varchar(20) NOT NULL DEFAULT 'draft',"
            " merged_into_id uuid,"
            " org_id uuid NOT NULL, site_id uuid NOT NULL,"
            " created_at timestamptz NOT NULL DEFAULT now(),"
            " created_by uuid NOT NULL,"
            " updated_at timestamptz NOT NULL DEFAULT now(),"
            " deleted_at timestamptz)"
        ))
        conn.execute(text(
            "INSERT INTO taxonomy_tag (name, status, org_id, site_id, created_by)"
            " VALUES ('既有标签', 'active', gen_random_uuid(), gen_random_uuid(),"
            " gen_random_uuid())"
        ))
    command.upgrade(cfg, "head")
    # The sibling row survives untouched.
    with engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM taxonomy_tag")).scalar()
    assert n == 1
    command.downgrade(cfg, "base")
    # Downgrade leaves the sibling-owned table alone (a sibling FK could exist).
    assert "taxonomy_tag" in _table_names(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE taxonomy_tag"))
    command.upgrade(cfg, "head")
