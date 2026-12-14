#!/usr/bin/env bash
# Back up the BJJ Tracker database from the running container.
# Usage:  scripts/backup.sh [copy-to-dir]
#   - writes data/backups/bjj-<timestamp>.sqlite3 (keeps the newest 30)
#   - if copy-to-dir is given, also copies the new backup there (e.g. a NAS or USB mount)
# Nightly cron example (crontab -e):
#   15 3 * * *  cd /path/to/BJJ-Tracker && scripts/backup.sh /mnt/nas/bjj-backups >> data/backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(docker compose exec -T -u 1000 bjj python -m app.backup --keep "${KEEP:-30}")
echo "$(date -Is) $out"
if [ $# -ge 1 ]; then
  newest=$(ls -1t "${BJJ_DATA_PATH:-./data}"/backups/bjj-*.sqlite3 | head -n1)
  mkdir -p "$1"
  cp -p "$newest" "$1/"
  echo "$(date -Is) copied $newest to $1/"
fi
