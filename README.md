# Tag Review Workflow: Proposal, Review, and Activation

Ticket S2-TAX-006 (Dictionary & Tag Center, Stage II — Data & Permissions
Foundation). Implements the tag review workflow: proposals for **new tags,
renames and merges** — raised by employees or by AI extraction — enter the
review queue (`taxonomy_proposal`); only a **knowledge administrator** (知识
管理员) review takes effect; rejections store a mandatory reason; AI-sourced
proposals must carry an evidence snippet; **a proposer can never review their
own proposal**.

## State machine (ticket vocabulary, verbatim)

```
pending ──approve──> approved   (terminal; the tag change is applied atomically)
pending ──reject ──> rejected   (terminal; reason stored, tag untouched)
```

`approved` / `rejected` have no outgoing transitions. Approve applies the
change and transitions the proposal in ONE database transaction:

- `create` (新标签) -> a new `taxonomy_tag` row with status `active`
- `rename` (改名) -> the tag's `name` is updated
- `merge` (合并) -> the tag's status becomes `merged`, `merged_into_id` set

## Layout

```
alembic.ini
migrations/
  env.py                        reads DATABASE_URL (env-only configuration)
  versions/0001_tag_review_workflow.py
src/tag_review/
  models.py                     TaxonomyProposal (+ minimal TaxonomyTag/History shape)
  db.py                         engine/session, DATABASE_URL env-only
  iam.py                        S2-IAM stub: identity + knowledge-admin role check
  tag_service.py                S2-TAX-001 stub: create/rename/merge mutations + audit rows
  service.py                    proposal state machine (create/approve/reject, row locks)
  app.py                        FastAPI endpoints
tests/                          31 pytest tests (run on PostgreSQL 16, not SQLite)
```

## Running

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/tag_review_test
alembic upgrade head
uvicorn tag_review.app:app --app-dir src --port 8080
```

## Running the tests

The suite requires a real PostgreSQL 16 (per the ticket's unified conventions);
it does not run on SQLite and never uses `create_all` — the schema is applied
through alembic.

```bash
export DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/tag_review_test
pytest
```

DATABASE_URL is REQUIRED from the environment — the suite refuses to start without it (no built-in default connection string anywhere in the code).

## API

| Method | Path | Behavior |
|---|---|---|
| POST | /taxonomy/proposals | 201 create; 422 invalid type/source, missing AI evidence, missing content refs |
| GET | /taxonomy/proposals | list, optional `?status=pending/approved/rejected` filter |
| POST | /taxonomy/proposals/{id}/approve | 200 approved + applied; 403 self-review or non-admin; 409 terminal / concurrent review; 404 missing |
| POST | /taxonomy/proposals/{id}/reject | 200 rejected + reason; 422 blank reason; 403/409/404 as above |

Identity headers (IAM stub): `X-User-Id` (UUID), `X-User-Role` (`knowledge_admin` for reviewers). The proposals list is authenticated and org-scoped.

## Rules enforced

1. **Self-review guard** — approve/reject compare the reviewer's user id with
   `taxonomy_proposal.created_by`; equal identities are refused with 403 before
   any state change. Identity, not role, is compared: a knowledge administrator
   cannot approve a proposal they proposed under the same identity, and role
   elevation does not bypass the guard.
2. **AI evidence rule** — `source='ai'` requires a non-empty (non-blank)
   evidence snippet; missing/blank is a 422 at the API boundary, so nothing
   enters the queue unverified. Evidence is stored verbatim. `source='user'`
   may omit evidence per the ticket wording.
3. **Apply-on-approve atomicity** — the tag mutation, the audit history row and
   the proposal transition commit in one transaction; a failure anywhere rolls
   the whole review back.
4. **Terminal states** — `approved`/`rejected` have no outgoing transitions;
   further review attempts return 409.
5. **Concurrency** — approve/reject take the proposal row lock with
   `SELECT ... FOR UPDATE NOWAIT`; a second reviewer racing on the same pending
   proposal gets 409 instead of queueing, so a double-apply is impossible.
6. **Rejection requires a reason** — blank/missing reason is a 422; the reason
   is stored and the tag is untouched.
7. **Migration ownership guard** — `taxonomy_tag` / `taxonomy_tag_history`
   belong to the sibling data-model ticket. This ticket's migration creates
   them on a fresh database ONLY, records ownership in
   `_tag_review_migration_meta`, and the downgrade drops them only when this
   migration created them and nothing references them. On an integrated
   database the sibling migration owns the tables and this migration leaves
   them (and their indexes) untouched, both on upgrade and downgrade.

## Integration points (for the core team)

| Stub here | Real dependency | What changes at integration time |
|---|---|---|
| `iam.get_current_user` (headers) | S2-IAM | replace header trust with real identity/role/data-scope resolution; role literal `knowledge_admin` maps to the IAM-defined 知识管理员 role |
| `tag_service.create_tag/rename_tag/merge_tag` | S2-TAX-001 tag CRUD service | route the three mutations through the real service (dict/code/parent fields, uniqueness, depth checks); this repo's minimal `taxonomy_tag` shape is then unused |
| `org_id/site_id = uuid.UUID(int=1)` in `app.create_proposal` | S2-IAM data scope | take the acting user's org/site scope from the resolved identity |
| `TaxonomyTagHistory` writes in `tag_service._history` | Audit SDK | replace the direct history insert with the shared audit SDK call |

## Conventions

Every business table carries `id` (UUID, `gen_random_uuid()`), `org_id`,
`site_id`, `created_at`, `created_by`, `updated_at`, `deleted_at` (soft
delete). `taxonomy_proposal.status` uses the exact vocabulary
`pending / approved / rejected`; `source` is `user / ai`; `proposal_type` is
`create / rename / merge` (新标签 / 改名 / 合并); `taxonomy_tag.status` keeps the
sibling ticket's vocabulary `draft / pending_review / active / deprecated /
merged`. Configuration and secrets come exclusively from environment variables
(`DATABASE_URL`). No third-party SDK that sends data overseas. All test data is
fictional.
