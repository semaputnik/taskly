#!/usr/bin/env bash
# The factory's gate. It runs from a job's worktree root and must exit 0 only
# when the branch is fit for review. It mirrors the CI workflows in
# .github/workflows (pre-commit, test-backend, playwright), minus the Docker
# image build, which stays CI-only.
#
#   bash factory/checks.sh            every stage, in order
#   bash factory/checks.sh <stage>    one stage: backend, frontend or e2e
#   bash factory/checks.sh e2e <file> one Playwright spec (any playwright test args)
#
# Each stage fits in one ten-minute call, so a builder that cannot wait in the
# background runs them one by one; `job gate` runs them all.
#
# Never touches the development stack: Postgres is a throwaway container on a
# free port, the app under test listens on a free port, and nothing binds
# 8000, 5173, 8010, 5174 or 8765. Never leaves files changed: the check-only
# form of every linter is used, and the client drift check restores what it
# generates. Needs Docker and Playwright's Chromium (`bunx playwright install
# chromium`, once).
set -euo pipefail

export UV_FROZEN=1
POSTGRES_IMAGE=postgres:18
STAGE="${1:-all}"
PLAYWRIGHT_ARGS=("${@:2}")

case "$STAGE" in
  all | backend | frontend | e2e) ;;
  *)
    echo "unknown stage: $STAGE (backend, frontend, e2e or none for all)" >&2
    exit 2
    ;;
esac

cleanup=()
on_exit() {
  local i
  for ((i = ${#cleanup[@]} - 1; i >= 0; i--)); do
    eval "${cleanup[$i]}" >/dev/null 2>&1 || true
  done
}
trap on_exit EXIT

free_port() {
  python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

# The app reads settings from .env, which a worktree does not have (it is
# gitignored). CI copies the tracked template; so does the gate. The real
# connection settings are exported below and take priority over the file.
prepare_env() {
  if [ ! -f .env ]; then
    cp .env.example .env
  fi
  export FASTAPI_ENV=development
}

# A throwaway Postgres on a free port; sets PG_PORT. The test session deletes
# every user in the database it reaches, so the gate must never reach the
# compose `db`: everything below points at this container.
start_postgres() {
  local name="taskly-gate-postgres-$$-$1"
  docker run -d --rm --name "$name" \
    -e POSTGRES_PASSWORD=gate -e POSTGRES_DB=app \
    -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql "$POSTGRES_IMAGE" >/dev/null
  cleanup+=("docker stop $name")
  for _ in $(seq 1 60); do
    docker exec "$name" pg_isready -U postgres -d app -h 127.0.0.1 >/dev/null 2>&1 && break
    sleep 1
  done
  docker exec "$name" pg_isready -U postgres -d app -h 127.0.0.1 >/dev/null
  PG_PORT="$(docker port "$name" 5432/tcp | head -1 | sed 's/.*://')"
  export POSTGRES_PASSWORD=gate
  export DATABASE_URL="postgresql://postgres:gate@127.0.0.1:${PG_PORT}/app"
}

install_backend() {
  echo "== backend: install"
  # From the root: syncing from backend/ drops the root's dev tools (prek, zizmor).
  uv sync --all-packages --quiet
}

install_frontend() {
  echo "== frontend: install"
  bun ci --silent
}

stage_backend() {
  install_backend
  prepare_env

  echo "== backend: lint, types"
  uv run ruff check --no-fix
  uv run ruff format --check
  uv run mypy backend/app
  uv run ty check backend/app

  echo "== backend: Postgres"
  start_postgres backend

  echo "== backend: migrations"
  (
    cd backend
    # Exactly one head; the whole chain applies to an empty database, every
    # downgrade works down to base, and the chain applies again from there.
    heads="$(uv run alembic heads)"
    if [ "$(printf '%s\n' "$heads" | grep -c .)" -gt 1 ]; then
      printf 'More than one Alembic head; re-parent the new migration onto the other head:\n%s\n' "$heads" >&2
      exit 1
    fi
    uv run alembic upgrade head
    uv run alembic downgrade base
    uv run alembic upgrade head
  )

  echo "== backend: tests"
  (
    cd backend
    # scripts/test.sh derives app_test on the same server from DATABASE_URL and
    # refuses to run when it cannot.
    uv run bash scripts/test.sh "gate" >/dev/null
    uv run coverage report --fail-under=90 | tail -3
  )
}

stage_frontend() {
  install_frontend
  install_backend
  prepare_env

  echo "== frontend: lint, unit tests, build"
  (
    cd frontend
    # Leftovers of an earlier e2e run (gitignored, not source) that biome
    # would otherwise check as JSON.
    rm -rf playwright/.auth test-results/.last-run.json
    bunx biome check --no-errors-on-unmatched --files-ignore-unknown=true ./
    bun run test:unit
    bun run build
  )

  echo "== repo: typos"
  uv run prek run typos --all-files

  echo "== frontend: generated client is up to date"
  # What scripts/generate-client.sh does, with biome formatting only the client.
  # The tree is put back as it was either way.
  generated=(frontend/src/client)
  restore_client() {
    git checkout -- "${generated[@]}" 2>/dev/null || true
    git clean -fdq -- "${generated[@]}"
  }
  cleanup+=("restore_client")
  (cd backend && uv run python -c "import app.main, json; print(json.dumps(app.main.app.openapi()))") >frontend/openapi.json
  bun run --filter frontend generate-client >/dev/null
  (cd frontend && bunx biome check --write --no-errors-on-unmatched src/client openapi.json >/dev/null 2>&1 || true)
  drift="$(git status --porcelain -- "${generated[@]}")"
  restore_client
  if [ -n "$drift" ]; then
    printf 'The generated client is stale; run `bash scripts/generate-client.sh` and commit:\n%s\n' "$drift" >&2
    exit 1
  fi
}

stage_e2e() {
  install_frontend
  install_backend
  prepare_env
  start_postgres e2e

  echo "== e2e: build and start the app"
  # The backend serves the built frontend on one free port, the way the CI
  # image does, so the browser reaches app and API as localhost (passkeys need
  # a secure origin; localhost is one). The frontend calls the API on its own
  # origin, as in the image (empty VITE_API_URL).
  local port
  port="$(free_port)"
  (cd frontend && VITE_API_URL= bun run build >/dev/null)
  export FRONTEND_HOST="http://localhost:${port}"
  export OUTBOUND_ALLOW_PRIVATE_ADDRESSES=true
  (cd backend && uv run alembic upgrade head >/dev/null)
  local log
  log="$(mktemp -t taskly-gate-backend)"
  (cd backend && exec uv run fastapi run --host 127.0.0.1 --port "$port" app/main.py) >"$log" 2>&1 &
  local backend_pid=$!
  cleanup+=("pkill -P $backend_pid; kill $backend_pid; rm -f '$log'")
  for _ in $(seq 1 60); do
    curl -fsS "http://127.0.0.1:${port}/api/v1/utils/health-check/" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -fsS "http://127.0.0.1:${port}/api/v1/utils/health-check/" >/dev/null || {
    tail -40 "$log" >&2
    exit 1
  }

  echo "== e2e: Playwright"
  (
    cd frontend
    # As CI: retries, and a test that only passes on a retry fails the run.
    # One worker: parallel browsers next to the Docker VM overheat the laptop.
    # Traces of failures stay in frontend/test-results/ (gitignored).
    PLAYWRIGHT_BASE_URL="http://localhost:${port}" VITE_API_URL="http://localhost:${port}" CI=1 \
      bunx playwright test --workers=1 --reporter=line --fail-on-flaky-tests --trace=retain-on-failure ${PLAYWRIGHT_ARGS[@]+"${PLAYWRIGHT_ARGS[@]}"}
  )
}

case "$STAGE" in
  backend) stage_backend ;;
  frontend) stage_frontend ;;
  e2e) stage_e2e ;;
  all)
    stage_backend
    stage_frontend
    stage_e2e
    ;;
esac

echo "== $STAGE: all checks passed"
