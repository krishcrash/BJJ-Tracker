#!/bin/sh
# Runs as root only long enough to make the data volume writable, then drops to uid 1000.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p /data
  if [ "$(stat -c %u /data)" != "1000" ]; then
    chown -R 1000:1000 /data
  fi
  exec setpriv --reuid=1000 --regid=1000 --init-groups "$@"
fi
exec "$@"
