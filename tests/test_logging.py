from conftest import example_session, node_id


def test_example_session_roundtrip(client, conn):
    payload = example_session(conn)
    r = client.post("/api/sessions", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    sid = body["id"]
    # struggled guard-leg switch + 2 went-poorly items -> 3 sticking points
    assert len(body["new_sticking_points"]) == 3
    assert body["redirect"].startswith(f"/sessions/{sid}/review")

    got = client.get(f"/api/sessions/{sid}").json()
    assert got["injury_note"] == "Left knee a bit sore"
    assert [i["part"] for i in got["items"]] == ["drill"] * 4 + ["spar"] * 3
    assert got["items"][4]["node_id"] is None  # own words, no move needed
    assert got["items"][4]["opened_up"].startswith("my post")
    titles = {r[0] for r in conn.execute("SELECT title FROM sticking_point")}
    assert titles == {"switching my guard leg while keeping the other wrapped under their foot",
                      "kept losing my guard", "posting let them take my back"}

    # pages render
    assert client.get(f"/sessions/{sid}").status_code == 200
    assert "kept losing my guard" in client.get(f"/sessions/{sid}").text
    assert client.get(f"/sessions/{sid}/edit").status_code == 200
    assert client.get("/sessions").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/log").status_code == 200


def test_empty_parts_allowed(client):
    r = client.post("/api/sessions", json={"date": "2026-12-11", "gi": "gi", "session_type": "Open mat", "items": []})
    assert r.status_code == 200
    assert r.json()["redirect"].endswith("msg=Saved")


def test_validation(client):
    assert client.post("/api/sessions", json={"date": "nope", "gi": "gi"}).status_code == 400
    assert client.post("/api/sessions", json={"date": "2026-12-11", "gi": "x"}).status_code == 400
    r = client.post("/api/sessions", json={"date": "2026-12-11", "gi": "gi",
                                            "items": [{"part": "spar", "sub": 1, "description": "x"}]})
    assert r.status_code == 400
    assert "submission" in r.json()["error"]


def test_blank_items_ignored(client):
    r = client.post("/api/sessions", json={"date": "2026-12-11", "gi": "gi",
                                            "items": [{"part": "drill"}, {"part": "drill", "description": "x"}]})
    sid = r.json()["id"]
    assert len(client.get(f"/api/sessions/{sid}").json()["items"]) == 1


def test_edit_keeps_ids_and_cleans_orphan_sps(client, conn):
    r = client.post("/api/sessions", json=example_session(conn))
    sid = r.json()["id"]
    s = client.get(f"/api/sessions/{sid}").json()
    items = s["items"]
    ids_before = [i["id"] for i in items]
    # drop "posting let them take my back" (last item) and edit a note
    items[0]["note"] = "edited"
    s["items"] = items[:-1]
    r = client.put(f"/api/sessions/{sid}", json=s)
    assert r.status_code == 200, r.text
    assert r.json()["new_sticking_points"] == []
    s2 = client.get(f"/api/sessions/{sid}").json()
    assert [i["id"] for i in s2["items"]] == ids_before[:-1]
    assert s2["items"][0]["note"] == "edited"
    titles = {r[0] for r in conn.execute("SELECT title FROM sticking_point")}
    assert "posting let them take my back" not in titles
    assert len(titles) == 2


def test_attach_to_existing_sticking_point(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    sp = conn.execute("SELECT id FROM sticking_point WHERE title='kept losing my guard'").fetchone()[0]
    r = client.post("/api/sessions", json={"date": "2026-12-12", "gi": "gi", "items": [
        {"part": "spar", "description": "guard passed again", "outcome": "bad", "sp_id": sp}]})
    assert r.json()["new_sticking_points"] == []
    assert conn.execute("SELECT COUNT(*) FROM sp_occurrence WHERE sticking_point_id=?", (sp,)).fetchone()[0] == 2


def test_submission_items_and_node_create(client, conn):
    r = client.post("/api/nodes", json={"name": "Dog fight leg switch", "kind": "move",
                                        "parent_id": node_id(conn, "Half guard (bottom) > Dog fight")})
    nid = r.json()["id"]
    assert any(n["id"] == nid for n in r.json()["nodes"])
    rnc = node_id(conn, "Back (top) > Back attacks > Rear naked choke")
    r = client.post("/api/sessions", json={"date": "2026-12-12", "gi": "nogi", "items": [
        {"part": "spar", "sub": 1, "outcome": "good", "node_id": rnc},
        {"part": "spar", "sub": 1, "outcome": "bad", "node_id": rnc},
        {"part": "drill", "node_id": nid}]})
    assert r.status_code == 200
    titles = [r[0] for r in conn.execute("SELECT title FROM sticking_point")]
    assert titles == ["Conceded: Rear naked choke"]


def test_recents_and_last_session(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    data = client.get("/api/nodes").json()
    assert node_id(conn, "Half guard (bottom) > Dog fight > Knee grab takedown") in data["recents"]
    assert "Copy from last session" in client.get("/log").text
