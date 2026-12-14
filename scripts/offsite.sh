#!/usr/bin/env bash
# Nightly backup plus an encrypted copy off the server (e.g. Google Drive), using rclone.
#
#   1. makes a local backup with scripts/backup.sh (data/backups/, newest 30 kept)
#   2. uploads any backups the remote doesn't have yet
#   3. deletes copies on the remote older than BJJ_REMOTE_KEEP_DAYS (default 365)
#   4. optionally pings a healthchecks.io URL, so you get an email if a night fails
#
# Settings: optional file offsite.env next to compose.yaml (not in git), e.g.
#   BJJ_REMOTE=bjjcrypt:
#   BJJ_REMOTE_KEEP_DAYS=365
#   BJJ_HEALTHCHECK_URL=https://hc-ping.com/your-uuid
#
# rclone must be configured for the user that runs this. From cron as root: sudo rclone config
# Nightly, in root's crontab (sudo crontab -e):
#   15 3 * * *  /path/to/BJJ-Tracker/scripts/offsite.sh >> /path/to/BJJ-Tracker/data/backups/backup.log 2>&1
# See the README, "Off-site backups".
set -uo pipefail
cd "$(dirname "$0")/.."

if [ -f offsite.env ]; then
  # shellcheck disable=SC1091
  . ./offsite.env
fi
REMOTE=${BJJ_REMOTE:-bjjcrypt:}
KEEP_DAYS=${BJJ_REMOTE_KEEP_DAYS:-365}
HC=${BJJ_HEALTHCHECK_URL:-}
BACKUPS="${BJJ_DATA_PATH:-./data}/backups"
FILES=(--include 'bjj-*.sqlite3')

log() { echo "$(date -Is) offsite: $*"; }
ping_hc() {  # ping_hc [suffix] [message]
  if [ -n "$HC" ]; then curl -fsS -m 10 --retry 3 "$HC${1:-}" --data-raw "${2:-}" >/dev/null 2>&1 || true; fi
}
fail() { log "FAILED: $*"; ping_hc /fail "$*"; exit 1; }

ping_hc /start
command -v rclone >/dev/null || fail "rclone is not installed (see README, Off-site backups)"
case "$REMOTE" in *:*) ;; *) fail "BJJ_REMOTE must look like name: or name:folder (got '$REMOTE')" ;; esac
rclone listremotes 2>/dev/null | grep -qxF "${REMOTE%%:*}:" \
  || fail "rclone has no remote called '${REMOTE%%:*}' for user $(id -un). Run rclone config as that user (sudo rclone config for cron as root)"

scripts/backup.sh || fail "local backup failed"
rclone copy "$BACKUPS" "$REMOTE" "${FILES[@]}" || fail "upload to $REMOTE failed"
rclone delete "$REMOTE" "${FILES[@]}" --min-age "${KEEP_DAYS}d" || fail "removing old copies on $REMOTE failed"
count=$(rclone lsf "$REMOTE" "${FILES[@]}" | wc -l) || fail "listing $REMOTE failed"
newest=$(ls -1t "$BACKUPS"/bjj-*.sqlite3 | head -n1)
rclone lsf "$REMOTE" "${FILES[@]}" | grep -qxF "$(basename "$newest")" || fail "$(basename "$newest") is not on $REMOTE after upload"

log "OK: $(basename "$newest") uploaded, $count backups on $REMOTE"
ping_hc "" "$count backups on $REMOTE"
