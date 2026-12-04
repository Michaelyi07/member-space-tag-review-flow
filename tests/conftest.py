# Test fixtures: real PostgreSQL 16 (per the ticket's unified conventions).
# DATABASE_URL is REQUIRED from the environment — no built-in default, per the
# env-only configuration rule. Export it before running pytest (see README).
import os

if not os.environ.get("DATABASE_URL"):
    raise RuntimeError(
        "DATABASE_URL must be exported in the environment (env-only configuration; "
        "see README 'Running the tests')"
    )

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tag_review.app import app  # noqa: E402  (import after DATABASE_URL is required)


@pytest.fixture(scope="session")
def engine():
    engine = create_engine(os.environ["DATABASE_URL"], future=True)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield engine
    command.downgrade(cfg, "base")
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(engine):
    # Wipe rows before each test so tests are order-independent. Tolerates the
    # migration tests that intentionally leave the database at alembic base
    # (tables absent).
    with engine.begin() as conn:
        for table in ("taxonomy_proposal", "taxonomy_tag_history", "taxonomy_tag"):
            conn.execute(
                text(
                    f"DO $$ BEGIN IF to_regclass('public.{table}') IS NOT NULL"
                    f" THEN EXECUTE 'DELETE FROM {table}'; END IF; END $$;"
                )
            )
    yield


@pytest.fixture()
def client(engine):
    with TestClient(app) as c:
        yield c


def create_proposal(client, *, user, role="user", proposal_type="create", source="user",
                    evidence=None, content=None):
    return client.post(
        "/taxonomy/proposals",
        json={"proposal_type": proposal_type, "source": source,
              "evidence": evidence, "content": content or {}},
        headers={"X-User-Id": user, "X-User-Role": role},
    )
