# Development rules

How code is written and tested in this repository: the working rules the software factory's preflight, builder and code reviewer read (`.claude/agents/factory-*.md`), and that any agent working here follows. The domain words are in `CONTEXT.md`, the requirements in `docs/features.md`, the decisions in `docs/adr/`.

## Commands

Run from the repo root unless a line says otherwise.

| What | Command |
|---|---|
| Install everything | `uv sync --all-packages` (from the root: syncing from `backend/` uninstalls prek and zizmor), `bun ci` |
| Lint and format before a commit | `uv run prek run --from-ref origin/<base> --to-ref HEAD --show-diff-on-failure`, then commit what it rewrote |
| Backend tests | `cd backend && TEST_DB_NAME=app_test_<n> uv run bash scripts/test.sh` |
| One backend test file | the same, with the path after the script: `... scripts/test.sh tests/api/routes/test_tasks.py` |
| Frontend unit tests | `cd frontend && bun run test:unit` |
| Regenerate the API client | `bash scripts/generate-client.sh` (after any backend API change; commit the result) |
| A new migration | `cd backend && uv run alembic revision --autogenerate -m "<what it does>"`, then read and fix it |
| The whole gate, as the factory runs it | `bash factory/checks.sh` from a worktree root, or one stage: `backend`, `frontend`, `e2e` |

`factory/checks.sh` is the reference for what CI checks. It mirrors `.github/workflows/{pre-commit,test-backend,playwright}.yml` without the Docker image build.

## Tests

### Never against the development database

The backend test session ends by deleting every user in the database it is connected to, and by cascade everything they own. `backend/scripts/test.sh` points it at a separate test database (`TEST_DB_NAME`, default `app_test`) and refuses to run when it can't. So:

- Run pytest only through `backend/scripts/test.sh`, or with `DATABASE_URL` exported at a database whose name ends in `_test`. Never `pytest` directly with the root `.env`: that is the `app` database the owner actually uses.
- Give each parallel worker its own test database (`TEST_DB_NAME=app_test_<issue>`).
- Never `docker compose down -v` and never the root `scripts/test.sh`: both destroy the development stack's volumes.

The factory gate is safe by construction: it starts a throwaway Postgres container on a free port and points everything at it.

### Backend

- Tests live in `backend/tests/`, mirroring `backend/app/`. API behaviour is tested through FastAPI's `TestClient` against a real Postgres; never SQLite and never a mocked session.
- Test what comes out (status codes, response bodies, rows, activity log entries), not which calls were made.
- Coverage stays at 90 % or above; CI fails below it (`coverage report --fail-under=90`).
- A test that depends on time fixes the clock.

### Frontend

- `bun test` unit tests next to the code in `frontend/src/` for logic: data mapping, states, hooks.
- Playwright specs in `frontend/tests/` for flows through screens, against the real backend. Each spec creates its own user through the private API (development only).
- Locally, Playwright runs with `--workers=1` and never against `:8000`/`:5173`: the specs write to whatever database the backend they reach uses. Use the gate's `e2e` stage, which brings up its own backend and database on free ports. Ports already taken on this machine: 8000 and 5173 (dev stack, shared with another project), 8010 and 5174 (demo stack), 8765.
- CI runs Playwright with `--fail-on-flaky-tests`: a test that passes only on a retry fails the run. Don't paper over a flake with a wait; fix its cause or report it.

## Migrations

- One Alembic history, in `backend/app/alembic/versions/`. Exactly one head at all times; a migration whose parent is no longer the head is re-pointed at the current head (`down_revision` and the `Revises:` line).
- Autogenerate is allowed; read the generated migration before committing it, and check it matches the models.
- Every migration has a working `downgrade` that undoes its upgrade: the gate runs `upgrade head`, `downgrade base`, `upgrade head`. `op.drop_table` does not drop the native enum types a table used: drop them explicitly, or the next upgrade fails.
- A new column on an existing table is nullable or has a server default, so the migration runs on a database that has rows.
- Migrations are high risk for the factory. Whether the approver may land one without a human is set in one place, `migration_auto_merge` in `factory/config.json`; issue comments don't change it.
- Before a release, a migration is checked against a database built at the last release tag with real-looking data, upgrading to head and back.

## Conventions

- English everywhere in the repository: code, comments, commit messages, issues, docs.
- The words of `CONTEXT.md` in code, tests and UI copy: bot users, not agents; archived and deleted are different states.
- One act, one transaction (ADR 0013): everything a request or tool call changes, its activity log entries and webhook outbox rows included, commits together.
- Commit subjects are imperative and end with the issue: `Let Changes wait for the reader before naming them (#351)`. Commits end with the `Co-Authored-By` trailer.
- A new setting goes into `backend/app/core/config.py` and `.env.example`; the server's `.env` gets it by hand at deploy time (there are no deploy secrets in GitHub).

## Tickets for the factory

A ticket is a GitHub issue labelled `ready-for-agent` (`docs/agents/issue-tracker.md`). It is one vertical slice:

- one behaviour a user or a bot user can see, through the backend and, when needed, one frontend screen;
- small enough for one agent session, roughly up to 400 changed lines excluding the generated client;
- buildable without a product decision: the acceptance criteria are checkable by the builder alone, and it says which neighbouring issue owns what is close by ("Out of scope, owned by #n").

These are always high risk, and get their own ticket:

- a migration (the ticket holds only its own slice);
- anything in sign-in, passkeys, tokens, bot users' scope and grants, webhooks or the Paperless connection;
- deletion and restore.

## Where decisions go

- **ADR** (`docs/adr/`, next number in `docs/agents/domain.md`) only when all three hold: the decision is hard to reverse, a future reader would be surprised by it without context, and it came from a real choice between alternatives.
- **`docs/features.md`**: requirements, as numbered `FR-XX.Y`.
- **`CONTEXT.md`**: domain terms, with no implementation detail.
- **The issue**: everything specific to one piece of work.

A factory job that would need to make an ADR-sized decision or change a requirement escalates to a human instead of writing it itself.
