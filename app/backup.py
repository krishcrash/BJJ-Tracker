"""Consistent online backup of the SQLite database (safe while the app is running).

    docker compose exec -T -u 1000 bjj python -m app.backup            # -> data/backups/
    docker compose exec -T -u 1000 bjj python -m app.backup --keep 60

Writes bjj-YYYYmmdd-HHMMSS.sqlite3 into <data dir>/backups, checks it, and keeps the newest
--keep files (default 30). Restore = stop the app, copy a backup over data/bjj.sqlite3
(and delete any bjj.sqlite3-wal / -shm next to it), start the app.
"""
import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from .db import data_dir, db_path


def backup(dest_dir: Path | None = None, keep: int = 30) -> Path:
    src_path = db_path()
    if not src_path.exists():
        raise SystemExit(f"No database at {src_path}")
    dest_dir = dest_dir or data_dir() / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    dest = dest_dir / f"bjj-{stamp}.sqlite3"
    i = 1
    while dest.exists():
        i += 1
        dest = dest_dir / f"bjj-{stamp}-{i}.sqlite3"
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    check = sqlite3.connect(dest)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0]
        n = check.execute("SELECT COUNT(*) FROM session").fetchone()[0]
    finally:
        check.close()
    if ok != "ok":
        dest.unlink(missing_ok=True)
        raise SystemExit(f"Backup failed integrity check: {ok}")
    backups = sorted(dest_dir.glob("bjj-*.sqlite3"), key=lambda p: p.stat().st_mtime_ns)
    for old in backups[:-keep] if keep > 0 else []:
        old.unlink()
    print(f"Backup written: {dest} ({n} sessions). Keeping newest {keep}.")
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Back up the BJJ Tracker database.")
    ap.add_argument("--dir", type=Path, help="where to write (default: <data dir>/backups)")
    ap.add_argument("--keep", type=int, default=30, help="how many backups to keep (default 30)")
    args = ap.parse_args(argv)
    backup(args.dir, args.keep)


if __name__ == "__main__":
    sys.exit(main())
