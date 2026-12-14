from app import db, repo


def test_migrate_and_seed_once(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = db.connect(path)
    assert db.migrate(conn) == 1
    assert db.seed(conn) is True
    n1 = conn.execute("SELECT COUNT(*) FROM node").fetchone()[0]
    assert n1 > 100
    assert conn.execute("SELECT COUNT(*) FROM link").fetchone()[0] > 10
    # editing then restarting never re-seeds
    conn.execute("UPDATE node SET name='Renamed' WHERE id=1")
    conn.commit()
    conn.close()
    conn = db.connect(path)
    assert db.migrate(conn) == 1
    assert db.seed(conn) is False
    assert conn.execute("SELECT COUNT(*) FROM node").fetchone()[0] == n1
    assert conn.execute("SELECT name FROM node WHERE id=1").fetchone()[0] == "Renamed"


def test_tree_depths(tmp_path):
    conn = db.connect(tmp_path / "t.sqlite3")
    db.migrate(conn); db.seed(conn)
    nodes = repo.load_nodes(conn)
    for n in nodes.values():
        assert n["depth"] == db.KINDS.index(n["kind"]), n["path"]
        assert n["description"], n["path"]


def test_health(client):
    assert client.get("/health").json() == {"ok": True}
