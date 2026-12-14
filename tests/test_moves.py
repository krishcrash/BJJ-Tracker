from app import analysis, repo
from conftest import example_session, node_id


def visible(r):
    """Page HTML without the embedded picker data."""
    return r.text.split('<dialog id="picker"')[0]

KNEE = "Half guard (bottom) > Dog fight > Knee grab takedown"


def test_tree_and_node_pages(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    r = client.get("/tree?view=all&mode=table")
    assert r.status_code == 200 and "Knee grab takedown" in r.text
    r = client.get("/tree?view=all&mode=diagram")
    assert r.status_code == 200 and "Half guard (bottom)" in r.text and "<svg" in r.text
    pos = node_id(conn, "Half guard (bottom)")
    r = client.get(f"/tree?mode=diagram&pos={pos}")
    assert "Knee grab takedown" in r.text and "Half guard (top)" in r.text  # external target of a link
    nid = node_id(conn, KNEE)
    r = client.get(f"/nodes/{nid}")
    assert r.status_code == 200
    assert "switching my guard leg" not in visible(r)  # that SP is on Switching guard leg, not here
    pos = node_id(conn, "Half guard (bottom)")
    r = client.get(f"/nodes/{pos}")
    assert "switching my guard leg" in visible(r)  # rolled up from below
    assert client.get("/moves").status_code == 200


def test_add_rename_and_history_follows(client, conn):
    parent = node_id(conn, "Half guard (bottom) > Dog fight")
    r = client.post("/nodes", data={"kind": "move", "name": "Leg switch", "parent_id": parent})
    assert r.status_code == 200
    nid = node_id(conn, "Half guard (bottom) > Dog fight > Leg switch")
    client.post("/api/sessions", json={"date": "2026-12-01", "gi": "gi",
                                       "items": [{"part": "drill", "node_id": nid, "outcome": "good"}]})
    client.post(f"/nodes/{nid}/edit", data={"name": "Guard leg switch", "kind": "move", "parent_id": parent,
                                            "description": "Swap legs", "gi_mode": "both"})
    assert conn.execute("SELECT name FROM node WHERE id=?", (nid,)).fetchone()[0] == "Guard leg switch"
    assert conn.execute("SELECT COUNT(*) FROM item WHERE node_id=?", (nid,)).fetchone()[0] == 1


def test_cannot_move_under_itself(client, conn):
    pos = node_id(conn, "Half guard (bottom)")
    child = node_id(conn, "Half guard (bottom) > Dog fight")
    r = client.post(f"/nodes/{pos}/edit", data={"name": "Half guard (bottom)", "kind": "subposition", "parent_id": child})
    assert r.status_code == 400


def test_merge_keeps_history(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    src = node_id(conn, KNEE)
    dst = node_id(conn, "Standing > Leg attacks > Single leg")
    client.post("/coach", data={"node_id": src, "question": "Which knee do I grab?", "back": "/"})
    n_items_before = conn.execute("SELECT COUNT(*) FROM item").fetchone()[0]
    r = client.post(f"/nodes/{src}/merge", data={"target_id": dst})
    assert r.status_code == 200
    assert conn.execute("SELECT COUNT(*) FROM item").fetchone()[0] == n_items_before
    assert conn.execute("SELECT COUNT(*) FROM item WHERE node_id=?", (src,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM item WHERE node_id=?", (dst,)).fetchone()[0] == 1
    assert conn.execute("SELECT merged_into_id FROM node WHERE id=?", (src,)).fetchone()[0] == dst
    # the knee grab -> half guard top link was carried over
    top = node_id(conn, "Half guard (top)")
    assert conn.execute("SELECT 1 FROM link WHERE from_node=? AND to_node=?", (dst, top)).fetchone()
    # old URL redirects to the merged one
    assert client.get(f"/nodes/{src}").url.path == f"/nodes/{dst}"
    # merged node gone from picker
    assert all(n["id"] != src for n in client.get("/api/nodes").json()["nodes"])
    # logging against an old id resolves to the merge target
    client.post("/api/sessions", json={"date": "2026-12-02", "gi": "gi", "items": [{"part": "drill", "node_id": src}]})
    assert conn.execute("SELECT COUNT(*) FROM item WHERE node_id=?", (dst,)).fetchone()[0] == 2


def test_archive_and_restore(client, conn):
    nid = node_id(conn, KNEE)
    client.post(f"/nodes/{nid}/archive")
    assert all(n["id"] != nid for n in client.get("/api/nodes").json()["nodes"])
    assert "Knee grab takedown" in client.get("/moves").text
    client.post(f"/nodes/{nid}/unarchive")
    assert any(n["id"] == nid for n in client.get("/api/nodes").json()["nodes"])


def test_links(client, conn):
    a = node_id(conn, "Mount (top) > Mount attacks > Armbar from mount")
    b = node_id(conn, "Back (top)")
    client.post(f"/nodes/{a}/links", data={"other_id": b, "direction": "out"})
    lid = conn.execute("SELECT id FROM link WHERE from_node=? AND to_node=?", (a, b)).fetchone()[0]
    assert f"{a}" and "Armbar from mount leads to Back (top)" in client.get(
        f"/tree?view=all&mode=diagram&pos={node_id(conn, 'Mount (top)')}").text
    client.post(f"/links/{lid}/delete", data={"back": f"/nodes/{a}"})
    assert not conn.execute("SELECT 1 FROM link WHERE id=?", (lid,)).fetchone()


def test_link_untagged_item_later(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    item = conn.execute("SELECT id FROM item WHERE description='kept losing my guard'").fetchone()[0]
    assert "kept losing my guard" in client.get("/untagged").text
    retention = node_id(conn, "Open guard (bottom) > Guard retention")
    assert client.post(f"/api/items/{item}/node", json={"node_id": retention}).status_code == 200
    assert conn.execute("SELECT node_id FROM item WHERE id=?", (item,)).fetchone()[0] == retention
    sp = conn.execute("SELECT node_id FROM sticking_point WHERE title='kept losing my guard'").fetchone()[0]
    assert sp == retention
    assert "kept losing my guard" not in visible(client.get("/untagged"))


def test_starring_never_changes_ratings(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    nodes = repo.load_nodes(conn)
    before = analysis.node_stats(conn, nodes)
    n_items = conn.execute("SELECT COUNT(*), GROUP_CONCAT(outcome) FROM item").fetchone()[:]
    for path in [KNEE, "Half guard (bottom)", "Back (top)"]:
        client.post(f"/nodes/{node_id(conn, path)}/star")
    lid = conn.execute("SELECT id FROM link LIMIT 1").fetchone()[0]
    client.post(f"/links/{lid}/star", data={"back": "/"})
    nodes = repo.load_nodes(conn)
    assert analysis.node_stats(conn, nodes) == before
    assert conn.execute("SELECT COUNT(*), GROUP_CONCAT(outcome) FROM item").fetchone()[:] == n_items
