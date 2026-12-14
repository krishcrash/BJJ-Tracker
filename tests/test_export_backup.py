import csv
import io
import sqlite3
import zipfile

from conftest import example_session, node_id

EXPECTED = {"sessions.csv", "injuries.csv", "items.csv", "sticking_points.csv", "sticking_point_history.csv",
            "focus_history.csv", "focus_checks.csv", "coach_questions.csv", "moves.csv", "links.csv", "README.txt"}


def _read(z, name):
    return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))


def test_export_contains_everything(client, conn):
    client.post("/api/sessions", json=example_session(conn))
    knee = node_id(conn, "Half guard (bottom) > Dog fight > Knee grab takedown")
    client.post(f"/nodes/{node_id(conn, 'Half guard (bottom) > Dog fight')}/star")  # star the sub-position
    sp = conn.execute("SELECT id FROM sticking_point WHERE title='kept losing my guard'").fetchone()[0]
    client.post(f"/sticking/{sp}/focus")
    client.post(f"/sticking/{sp}/status", data={"status": "improving", "note": "frames better"})
    r = client.post("/api/sessions", json={"date": "2026-12-12", "gi": "gi", "items": [
        {"part": "spar", "description": "x", "outcome": "good"}]})
    fid = conn.execute("SELECT id FROM focus").fetchone()[0]
    client.post(f"/sessions/{r.json()['id']}/review", data={f"focus_{fid}": "tried"})
    client.post("/coach", data={"node_id": knee, "question": "Near or far knee?"})

    res = client.get("/export.zip")
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(res.content))
    assert set(z.namelist()) == EXPECTED

    items = _read(z, "items.csv")
    assert {i["drilled_or_sparred"] for i in items} == {"drilled", "sparred"}
    knee_row = [i for i in items if i["move"] == "Knee grab takedown"][0]
    assert knee_row["in_my_game"] == "yes"  # under the starred sub-position
    assert knee_row["goal"] == "takedown" and knee_row["top_or_bottom"] == "bottom"
    own = [i for i in items if i["own_words"] == "kept losing my guard"][0]
    assert own["move"] == "" and own["in_my_game"] == "" and own["outcome"] == "went poorly"
    assert own["sticking_points"] == "kept losing my guard"
    switch = [i for i in items if i["struggled_with"]][0]
    assert switch["outcome"] == "went well" and switch["sticking_point_ids"]

    assert _read(z, "injuries.csv")[0]["injury_note"] == "Left knee a bit sore"
    assert _read(z, "sessions.csv")[0]["injury_note"] == "Left knee a bit sore"
    hist = _read(z, "sticking_point_history.csv")
    assert any(h["note"] == "frames better" for h in hist)
    fh = _read(z, "focus_history.csv")
    assert fh[0]["sticking_point"] == "kept losing my guard" and fh[0]["tried"] == "1" and fh[0]["active"] == "yes"
    assert _read(z, "focus_checks.csv")[0]["result"] == "tried"
    cq = _read(z, "coach_questions.csv")
    assert cq[0]["question"] == "Near or far knee?" and cq[0]["in_my_game"] == "yes"
    moves = _read(z, "moves.csv")
    assert any(m["name"] == "Knee grab takedown" and m["times_drilled"] == "1" for m in moves)
    assert len(_read(z, "links.csv")) > 10
    assert client.get("/export").status_code == 200


def test_backup_and_restore(client, conn, tmp_path):
    from app import backup, db
    client.post("/api/sessions", json=example_session(conn))
    dest = backup.backup(keep=2)
    b = sqlite3.connect(dest)
    assert b.execute("SELECT COUNT(*) FROM session").fetchone()[0] == 1
    assert b.execute("SELECT COUNT(*) FROM sticking_point").fetchone()[0] == 3
    b.close()
    for _ in range(3):
        backup.backup(keep=2)
    assert len(list((db.data_dir() / "backups").glob("bjj-*.sqlite3"))) <= 2


def test_settings_session_types(client):
    client.post("/settings", data={"session_types": "Class\nComp class\n\nClass\nOpen mat"})
    page = client.get("/log").text
    assert "Comp class" in page and "Drilling" not in page.split('id="session-types"')[1].split("</div>")[0]
    assert client.post("/settings", data={"session_types": "  "}).status_code == 400
