from app import analysis, mygame, repo
from conftest import node_id

UH = "Half guard (bottom) > Dog fight > Get the underhook"
UP = "Half guard (bottom) > Dog fight > Come up to dog fight"
BT = "Half guard (bottom) > Dog fight > Dog fight back take"


def _game(conn):
    nodes = repo.load_nodes(conn)
    links = [dict(r) for r in conn.execute("SELECT * FROM link")]
    stats = analysis.node_stats(conn, nodes)
    _, sp_all = analysis.open_sp_counts(conn, nodes)
    return mygame.build(nodes, links, stats, sp_all)


def test_connecting_steps(client, conn):
    uh, back = node_id(conn, UH), node_id(conn, "Back (top)")
    client.post(f"/nodes/{uh}/star")
    client.post(f"/nodes/{back}/star")
    g = _game(conn)
    assert g["core"] == {uh, back}
    assert g["connecting"] == {node_id(conn, UP), node_id(conn, BT)}
    assert node_id(conn, "Half guard (bottom)") in g["context"]
    assert node_id(conn, "Mount (top)") not in g["visible"]
    page = client.get("/tree?view=mine&mode=diagram").text
    assert "connecting step" in page and "Dog fight back take" in page and "Mount (top)" not in page
    page = client.get("/tree?view=mine&mode=table").text
    assert "connecting step" in page and "Dog fight back take" in page and "Armbar from mount" not in page


def test_weak_and_stale_flags(client, conn):
    uh = node_id(conn, UH)
    client.post(f"/nodes/{uh}/star")
    g = _game(conn)
    assert g["flags"][uh]["stale"] and not g["flags"][uh]["weak"]
    for d in ("2026-12-01", "2026-12-03", "2026-12-05", "2026-12-07"):
        client.post("/api/sessions", json={"date": d, "gi": "gi", "items": [
            {"part": "spar", "node_id": uh, "outcome": "bad", "sp_id": None}]})
    g = _game(conn)
    assert g["flags"][uh]["weak"]  # 0/4: even the optimistic bound is under 50%
    assert g["flags"][uh]["sps"] >= 1


def test_starred_link_pulls_in_endpoints(client, conn):
    lid = conn.execute("SELECT id FROM link WHERE from_node=? AND to_node=?",
                       (node_id(conn, UP), node_id(conn, BT))).fetchone()[0]
    client.post(f"/links/{lid}/star", data={"back": "/"})
    g = _game(conn)
    assert g["core"] == {node_id(conn, UP), node_id(conn, BT)}


def test_view_choice_remembered(client):
    client.get("/tree?view=mine")
    assert "Nothing starred yet" in client.get("/tree").text
