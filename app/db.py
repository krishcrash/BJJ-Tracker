"""SQLite access: connection, migrations and first-run seeding."""
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import yaml

APP_DIR = Path(__file__).parent
MIGRATIONS_DIR = APP_DIR / "migrations"
SEED_FILE = APP_DIR / "seed" / "moves.yaml"

DEFAULT_SESSION_TYPES = ["Class", "Open mat", "Private", "Competition", "Drilling", "Other"]


def data_dir() -> Path:
    d = Path(os.environ.get("BJJ_DATA_DIR", "data-dev"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "bjj.sqlite3"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_db():
    """FastAPI dependency: one connection per request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    current = row[0] or 0
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version = int(f.name.split("_", 1)[0])
        if version > current:
            with conn:
                conn.executescript("BEGIN;" + f.read_text() + f";INSERT INTO schema_version VALUES ({version});COMMIT;")
            current = version
    return current


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO setting(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


KINDS = ["position", "subposition", "move"]


def seed(conn: sqlite3.Connection) -> bool:
    """Load the starter move list once. Never touches the tree again after that."""
    if get_setting(conn, "seeded"):
        return False
    data = yaml.safe_load(SEED_FILE.read_text())
    ts = now()
    paths: dict[str, int] = {}

    def add(entry, parent_id, depth, prefix):
        cur = conn.execute(
            "INSERT INTO node(kind,parent_id,name,description,gi_mode,is_starter,created_at,updated_at)"
            " VALUES(?,?,?,?,?,1,?,?)",
            (KINDS[depth], parent_id, entry["name"], (entry.get("description") or "").strip(),
             entry.get("gi", "both"), ts, ts),
        )
        path = f"{prefix} > {entry['name']}" if prefix else entry["name"]
        paths[path.lower()] = cur.lastrowid
        for child in entry.get("children") or []:
            add(child, cur.lastrowid, depth + 1, path)

    with conn:
        for entry in data["tree"]:
            add(entry, None, 0, "")
        for frm, to in (data.get("links") or []):
            a, b = paths.get(frm.lower()), paths.get(to.lower())
            if a is None or b is None:
                raise ValueError(f"seed link refers to unknown node: {frm!r} -> {to!r}")
            conn.execute("INSERT INTO link(from_node,to_node,created_at) VALUES(?,?,?)", (a, b, ts))
        if get_setting(conn, "session_types") is None:
            set_setting(conn, "session_types", DEFAULT_SESSION_TYPES)
        set_setting(conn, "seeded", True)
    return True


def init_db(path: Path | None = None) -> None:
    conn = connect(path)
    try:
        migrate(conn)
        seed(conn)
    finally:
        conn.close()
