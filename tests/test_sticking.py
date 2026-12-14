from conftest import example_session, node_id


def _sp(conn, title):
    return conn.execute("SELECT id FROM sticking_point WHERE title=?", (title,)).fetchone()[0]


def test_status_history_kept(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    sp = _sp(conn, "kept losing my guard")
    client.post(f"/sticking/{sp}/status", data={"status": "improving", "note": "better frames"})
    client.post(f"/sticking/{sp}/status", data={"status": "solved"})
    client.post(f"/sticking/{sp}/status", data={"status": "struggling", "note": "back again"})
    hist = [tuple(r) for r in conn.execute(
        "SELECT status, note FROM sp_status_log WHERE sticking_point_id=? ORDER BY id", (sp,))]
    assert [h[0] for h in hist] == ["struggling", "improving", "solved", "struggling"]
    assert hist[1][1] == "better frames"
    r = client.get(f"/sticking/{sp}")
    assert r.status_code == 200 and "better frames" in r.text and "back again" in r.text
    assert client.get("/sticking").status_code == 200


def test_open_sps_shown_when_logging_move_again(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    switch = node_id(conn, "Half guard (bottom) > Knee shield > Switching guard leg")
    data = client.get("/api/nodes").json()
    assert [s["title"] for s in data["openSps"][str(switch)]] == [
        "switching my guard leg while keeping the other wrapped under their foot"]
    sp = data["openSps"][str(switch)][0]["id"]
    client.post(f"/sticking/{sp}/status", data={"status": "solved"})
    assert str(switch) not in client.get("/api/nodes").json()["openSps"]


def test_review_merges_into_existing(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    old = _sp(conn, "kept losing my guard")
    r = client.post("/api/sessions", json={"date": "2026-12-12", "gi": "gi", "items": [
        {"part": "spar", "description": "guard got passed", "outcome": "bad"}]})
    new = r.json()["new_sticking_points"][0]
    page = client.get(r.json()["redirect"])
    assert "Same as: kept losing my guard" in page.text
    client.post(f"/sessions/{r.json()['id']}/review", data={f"same_{new}": str(old)})
    assert not conn.execute("SELECT 1 FROM sticking_point WHERE id=?", (new,)).fetchone()
    assert conn.execute("SELECT COUNT(*) FROM sp_occurrence WHERE sticking_point_id=?", (old,)).fetchone()[0] == 2


def test_edit_and_merge(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    a, b = _sp(conn, "kept losing my guard"), _sp(conn, "posting let them take my back")
    ret = node_id(conn, "Open guard (bottom) > Guard retention")
    client.post(f"/sticking/{a}/edit", data={"title": "Guard retention vs pressure", "node_id": ret})
    assert tuple(conn.execute("SELECT title, node_id FROM sticking_point WHERE id=?", (a,)).fetchone()) == (
        "Guard retention vs pressure", ret)
    client.post(f"/sticking/{b}/merge", data={"target_id": a})
    assert conn.execute("SELECT COUNT(*) FROM sp_occurrence WHERE sticking_point_id=?", (a,)).fetchone()[0] == 2
    assert client.get(f"/sticking/{b}").status_code == 404
