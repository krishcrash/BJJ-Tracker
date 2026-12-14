import pytest

from conftest import example_session, node_id


def _sp(conn, title):
    return conn.execute("SELECT id FROM sticking_point WHERE title=?", (title,)).fetchone()[0]


def test_focus_limit_checks_and_history(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    a, b, c = (_sp(conn, t) for t in ["kept losing my guard", "posting let them take my back",
                                       "switching my guard leg while keeping the other wrapped under their foot"])
    client.post(f"/sticking/{a}/focus")
    client.post(f"/sticking/{b}/focus")
    assert client.post(f"/sticking/{c}/focus").status_code == 400  # max two
    home = client.get("/").text
    assert "kept losing my guard" in home and "posting let them take my back" in home

    # after a sparring session we're asked about the focus
    r = client.post("/api/sessions", json={"date": "2026-12-13", "gi": "gi", "items": [
        {"part": "spar", "description": "good guard retention", "outcome": "good"}]})
    sid = r.json()["id"]
    assert r.json()["redirect"] == f"/sessions/{sid}/review"
    page = client.get(r.json()["redirect"]).text
    assert "Did you try your focus" in page
    fa = conn.execute("SELECT id FROM focus WHERE sticking_point_id=?", (a,)).fetchone()[0]
    fb = conn.execute("SELECT id FROM focus WHERE sticking_point_id=?", (b,)).fetchone()[0]
    client.post(f"/sessions/{sid}/review", data={f"focus_{fa}": "worked", f"focus_{fb}": "not_tried"})
    assert conn.execute("SELECT result FROM focus_check WHERE focus_id=?", (fa,)).fetchone()[0] == "worked"
    assert "worked 1" in client.get("/").text

    # a drill-only session doesn't ask
    r = client.post("/api/sessions", json={"date": "2026-12-14", "gi": "gi", "items": [
        {"part": "drill", "description": "solo drills"}]})
    assert "review" not in r.json()["redirect"]

    # solving ends the focus, which stays in history
    client.post(f"/sticking/{a}/status", data={"status": "solved"})
    assert conn.execute("SELECT ended_at FROM focus WHERE id=?", (fa,)).fetchone()[0] is not None
    page = client.get("/focus").text
    assert "kept losing my guard" in page
    client.post(f"/focus/{fb}/end")
    client.post(f"/sticking/{c}/focus")
    assert conn.execute("SELECT COUNT(*) FROM focus WHERE ended_at IS NULL").fetchone()[0] == 1


def test_coach_questions(client, conn):
    nid = node_id(conn, "Half guard (bottom) > Dog fight > Knee grab takedown")
    client.post("/coach", data={"node_id": nid, "question": "Which knee do I grab?"})
    qid = conn.execute("SELECT id FROM coach_question").fetchone()[0]
    assert "Which knee do I grab?" in client.get("/coach").text
    client.post(f"/coach/{qid}/answer", data={"answer": "The far one, then drive."})
    page = client.get(f"/nodes/{nid}").text
    assert "The far one, then drive." in page
    # shown on the parent position too, and in picker data
    pos = node_id(conn, "Half guard (bottom) > Dog fight")
    assert "Which knee do I grab?" in client.get(f"/nodes/{pos}").text
    assert client.get("/api/nodes").json()["coach"][str(nid)][0]["a"] == "The far one, then drive."
    client.post(f"/coach/{qid}/delete")
    assert conn.execute("SELECT COUNT(*) FROM coach_question").fetchone()[0] == 0


def test_editing_doesnt_reask_focus(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    sp = _sp(conn, "kept losing my guard")
    client.post(f"/sticking/{sp}/focus")
    s = client.get("/api/sessions/1").json()
    s["notes"] = "typo fixed"
    r = client.put("/api/sessions/1", json=s)
    assert r.json()["redirect"] == "/sessions/1?msg=Saved"
