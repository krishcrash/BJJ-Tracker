#!/usr/bin/env bash
# End-to-end container test: data survives restarts and rebuilds, and a backup restores.
# Uses its own throwaway data folder, port and compose project, so it never touches ./data.
# Usage: scripts/persistence_test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PORT=${TEST_PORT:-18080}
WORK=$(mktemp -d)
export COMPOSE_PROJECT_NAME=bjjtest BJJ_PORT=$PORT BJJ_DATA_PATH=$WORK/data
URL=http://127.0.0.1:$PORT
pass() { echo "  ✔ $*"; }
fail() { echo "  ✘ $*"; docker compose logs --tail 50 || true; exit 1; }
cleanup() { docker compose down -v --remove-orphans >/dev/null 2>&1 || true
            docker run --rm -v "$WORK:/w" python:3.13-slim rm -rf /w/data /w/restore >/dev/null 2>&1 || true
            rm -rf "$WORK"; }
trap cleanup EXIT

wait_up() {
  for _ in $(seq 1 60); do curl -sf "$URL/health" >/dev/null && return 0; sleep 1; done
  fail "app did not come up on $URL"
}
check_data() {
  curl -sf "$URL/api/sessions/1" | grep -q '"injury_note":"Left knee a bit sore"' || fail "session missing ($1)"
  curl -sf "$URL/sticking" | grep -q "kept losing my guard" || fail "sticking point missing ($1)"
  curl -sf "$URL/" | grep -q "kept losing my guard" || fail "focus missing from Home ($1)"
  curl -sf "$URL/coach" | grep -q "Near or far knee" || fail "coach question missing ($1)"
  pass "data intact after $1"
}

echo "1. build and start (data in $BJJ_DATA_PATH)"
mkdir -p "$BJJ_DATA_PATH"
docker compose up -d --build >/dev/null
wait_up; pass "up"

echo "2. log a session, a focus and a coach question"
KNEE=$(curl -sf "$URL/api/nodes" | python3 -c 'import json,sys; print(next(n["id"] for n in json.load(sys.stdin)["nodes"] if n["name"]=="Knee grab takedown"))')
curl -sf -X POST "$URL/api/sessions" -H 'Content-Type: application/json' -d "{
  \"date\": \"2026-12-10\", \"gi\": \"nogi\", \"session_type\": \"Class\", \"duration_min\": 90,
  \"injury_note\": \"Left knee a bit sore\",
  \"items\": [
    {\"part\": \"drill\", \"node_id\": $KNEE, \"outcome\": \"good\"},
    {\"part\": \"spar\", \"description\": \"kept losing my guard\", \"outcome\": \"bad\"}]}" >/dev/null || fail "could not log"
SP=$(docker compose exec -T -u 1000 bjj python -c "import sqlite3; print(sqlite3.connect('/data/bjj.sqlite3').execute(\"select id from sticking_point where title='kept losing my guard'\").fetchone()[0])")
curl -sf -o /dev/null -X POST "$URL/sticking/$SP/focus"
curl -sf -o /dev/null -X POST "$URL/coach" --data-urlencode "node_id=$KNEE" --data-urlencode "question=Near or far knee?"
check_data "logging"

echo "3. restart the container"
docker compose restart >/dev/null; wait_up; check_data "restart"

echo "4. down + up (container recreated)"
docker compose down >/dev/null; docker compose up -d >/dev/null; wait_up; check_data "down/up"

echo "5. rebuild image and recreate"
docker compose up -d --build --force-recreate >/dev/null; wait_up; check_data "rebuild"

echo "6. backup, then restore into a fresh data folder"
docker compose exec -T -u 1000 bjj python -m app.backup | sed 's/^/     /'
B=$(ls -1t "$BJJ_DATA_PATH"/backups/bjj-*.sqlite3 | head -n1)
[ -f "$B" ] || fail "no backup file"
pass "backup file on the host: $(basename "$B")"
docker compose down >/dev/null
mkdir -p "$WORK/restore"
cp "$B" "$WORK/restore/bjj.sqlite3"
export BJJ_DATA_PATH=$WORK/restore
docker compose up -d >/dev/null; wait_up; check_data "restore from backup"

echo "All persistence checks passed."
