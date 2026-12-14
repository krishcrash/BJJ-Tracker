import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BJJ_DATA_DIR", str(tmp_path))
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def conn(client):
    from app.db import connect
    c = connect()
    yield c
    c.close()


def node_id(conn, path):
    """Find a node by its 'A > B > C' path."""
    from app import repo
    for n in repo.load_nodes(conn).values():
        if n["path"].lower() == path.lower():
            return n["id"]
    raise KeyError(path)


EXAMPLE_PATHS = {
    "dogfight": "Half guard (bottom) > Dog fight > Come up to dog fight",
    "knee": "Half guard (bottom) > Dog fight > Knee grab takedown",
    "shin": "Half guard (bottom) > Dog fight > Shin grab roll",
    "switch": "Half guard (bottom) > Knee shield > Switching guard leg",
}


def example_session(conn, date="2026-12-10"):
    """The example from the brief."""
    ids = {k: node_id(conn, p) for k, p in EXAMPLE_PATHS.items()}
    return {
        "date": date, "gi": "nogi", "session_type": "Class", "duration_min": 90,
        "notes": "Half guard week.", "injury_note": "Left knee a bit sore",
        "items": [
            {"part": "drill", "node_id": ids["dogfight"], "description": "half guard to dog fight", "outcome": "good"},
            {"part": "drill", "node_id": ids["knee"], "outcome": "good", "side": "bottom", "goal": "takedown"},
            {"part": "drill", "node_id": ids["shin"], "outcome": "good", "goal": "sweep"},
            {"part": "drill", "node_id": ids["switch"], "outcome": "good",
             "struggle": "switching my guard leg while keeping the other wrapped under their foot"},
            {"part": "spar", "description": "stopped their roll by posting", "outcome": "good",
             "opened_up": "my post stopped the roll but gave up my back"},
            {"part": "spar", "description": "kept losing my guard", "outcome": "bad"},
            {"part": "spar", "description": "posting let them take my back", "outcome": "bad"},
        ],
    }
