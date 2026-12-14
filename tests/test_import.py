import re
from datetime import date, timedelta

from app import importer, repo
from conftest import node_id

RECENT = (date.today() - timedelta(days=10)).strftime("%d/%m/%Y")
OLD1 = "03/04/2025"
OLD2 = "10/04/2025"

PER_SESSION = f"""Date,Gi?,Length,Drilled,Went well,Went poorly,Subs I got,Got tapped by,Notes,Injuries
{OLD1},No-gi,1.5h,"Knee grab takedown, Shin grab roll",Knee slice,"kept losing my guard; Knee grab takedown",Rear naked choke,,Good class,
,,,,,,,,second line of notes,
{OLD2},gi,60,Scissor sweep,,kept losing my guard,,Triangle from guard,,sore knee
{RECENT},nogi,90,,,Knee grab takedown,,,,
not a date,gi,60,Armbar,,,,,,
"""

PER_ROW = """Date,Technique,Drill/Spar,Result,Notes
2025-05-01,Knee slice,drill,good,
2025-05-01,knee slice!,sparring,failed,they underhooked
2025-05-01,Berimbolo,spar,,
"""


def _parse(text):
    return importer.parse_csv(text)


def test_cell_parsers():
    assert importer.parse_date("03/04/2025") == date(2025, 4, 3)
    assert importer.parse_date("03/04/2025", dayfirst=False) == date(2025, 3, 4)
    assert importer.parse_date("Tue 3rd June 2025") == date(2025, 6, 3)
    assert importer.parse_date("2025-06-03 00:00:00") == date(2025, 6, 3)
    assert importer.parse_date("45811") == date(2025, 6, 3)  # Excel serial
    assert importer.parse_date("Sept 5, 2025") == date(2025, 9, 5)
    assert importer.parse_date("soon") is None
    assert importer.parse_minutes("1.5h") == 90 and importer.parse_minutes("1h 15m") == 75
    assert importer.parse_minutes("1:30") == 90 and importer.parse_minutes("60") == 60 and importer.parse_minutes("2") == 120
    assert importer.parse_gi("No-Gi", "gi") == "nogi" and importer.parse_gi("GI", "nogi") == "gi"
    assert importer.parse_gi("", "nogi") == "nogi"
    assert importer.parse_outcome("worked well") == "good" and importer.parse_outcome("didn't work") == "bad"
    assert importer.parse_outcome("✓") == "good" and importer.parse_outcome("meh") is None
    assert importer.split_items("- Armbar\n- Triangle; Kimura", commas=False) == ["Armbar", "Triangle", "Kimura"]
    assert importer.split_items("Armbar, Triangle", commas=True) == ["Armbar", "Triangle"]


def test_placeholders_and_session_types():
    assert importer.is_blank("None noted") and importer.is_blank(" n/a ") and importer.is_blank("Unspecified")
    assert not importer.is_blank("None of my sweeps worked")
    types = ["Class", "Open mat", "Private", "Competition", "Drilling", "Other"]
    assert importer._session_type("Morning Class (20 min drilling)", types, "Class") == ("Class", "Morning Class (20 min drilling)")
    assert importer._session_type("open mat", types, "Class") == ("Open mat", "")
    assert importer._session_type("Session", types, "Class") == ("Class", "")
    assert importer._session_type("Seminar", types, "Class") == ("Class", "Seminar")


def test_semicolon_columns_keep_commas(conn):
    header, body = _parse('Date,Format,Bottlenecks & Fixes,Injury\n2026-11-12,No-Gi,"gassed out; frames too high, hips free",None noted\n'
                          '2026-11-13,Unspecified,None noted,\n')
    m = importer.guess_mapping(header, body)
    assert m == ["date", "gi", "struggle", "injury"]
    b = importer.build(conn, header, body, m, {})
    s1, s2 = b["sessions"]
    assert [i["description"] for i in s1["items"]] == ["gassed out", "frames too high, hips free"]
    assert s1["gi"] == "nogi" and s1["injury_note"] == "" and s2["items"] == [] and s2["gi"] == "gi"


def test_guess_mapping():
    header, body = _parse(PER_SESSION)
    m = dict(zip(header, importer.guess_mapping(header, body)))
    assert m == {"Date": "date", "Gi?": "gi", "Length": "duration", "Drilled": "drill",
                 "Went well": "spar_good", "Went poorly": "spar_bad", "Subs I got": "sub_good",
                 "Got tapped by": "sub_bad", "Notes": "notes", "Injuries": "injury"}
    header, body = _parse(PER_ROW)
    assert importer.guess_mapping(header, body) == ["date", "move", "part", "outcome", "notes"]


def test_excel_and_empty_files_are_refused():
    for bad in ("PK\x03\x04junk", "", "Date\n"):
        try:
            importer.parse_csv(bad)
            raise AssertionError("should refuse")
        except importer.ImportError_:
            pass


def test_build_per_session_layout(conn):
    header, body = _parse(PER_SESSION)
    b = importer.build(conn, header, body, importer.guess_mapping(header, body), {"default_gi": "gi"})
    assert [s["date"] for s in b["sessions"]][:2] == ["2025-04-03", "2025-04-10"]
    assert len(b["sessions"]) == 3
    assert b["errors"] == [(6, "Couldn't read the date “not a date”")]
    s1 = b["sessions"][0]
    assert s1["gi"] == "nogi" and s1["duration_min"] == 90
    assert s1["notes"] == "Good class\nsecond line of notes"  # blank-date row joins the session above
    kinds = [(i["part"], i["outcome"], i["sub"], i["node_id"] is not None) for i in s1["items"]]
    assert kinds == [("drill", None, 0, True), ("drill", None, 0, True), ("spar", "good", 0, True),
                     ("spar", "bad", 0, False), ("spar", "bad", 0, True), ("spar", "good", 1, True)]
    assert b["sessions"][1]["injury_note"] == "sore knee"
    assert ("kept losing my guard", 2) in b["unmatched"]


def test_build_per_row_layout_and_links(conn):
    header, body = _parse(PER_ROW)
    mapping = importer.guess_mapping(header, body)
    b = importer.build(conn, header, body, mapping, {})
    assert len(b["sessions"]) == 1
    items = b["sessions"][0]["items"]
    knee = node_id(conn, "Guard passing (top) > Pressure passes > Knee slice")
    assert [(i["part"], i["outcome"], i["node_id"]) for i in items][:2] == [("drill", "good", knee), ("spar", "bad", knee)]
    assert b["sessions"][0]["notes"] == "they underhooked"
    # "Berimbolo" matches; link an unknown name by hand
    assert items[2]["node_id"] == node_id(conn, "Open guard (bottom) > De La Riva > Berimbolo")
    header, body = _parse("Date,Drilled\n2025-05-02,my sneaky sweep\n2025-05-03,My sneaky sweep\n")
    scissor = node_id(conn, "Closed guard (bottom) > Closed guard sweeps > Scissor sweep")
    b = importer.build(conn, header, body, ["date", "drill"], {}, {"my sneaky sweep": scissor})
    assert [i["node_id"] for s in b["sessions"] for i in s["items"]] == [scissor, scissor]
    assert b["unmatched"] == []


def test_run_groups_sticking_points_and_respects_mode(conn):
    header, body = _parse(PER_SESSION)
    b = importer.build(conn, header, body, importer.guess_mapping(header, body), {})
    res = importer.run(conn, b, "recent")
    assert len(res["session_ids"]) == 3
    sps = {r["title"]: dict(r) for r in conn.execute(
        "SELECT sp.*, (SELECT COUNT(*) FROM sp_occurrence o WHERE o.sticking_point_id=sp.id) AS n FROM sticking_point sp")}
    # repeats share one sticking point
    assert sps["kept losing my guard"]["n"] == 2
    assert sps["Knee grab takedown"]["n"] == 2
    # last seen long ago -> solved; seen 10 days ago -> still open
    assert sps["kept losing my guard"]["status"] == "solved"
    assert sps["Knee grab takedown"]["status"] == "struggling"
    assert sps["Conceded: Triangle from guard"]["status"] == "solved"


def test_reimport_skips_existing_dates_and_undo(client, conn):
    header, body = _parse(PER_SESSION)
    mapping = importer.guess_mapping(header, body)
    importer.run(conn, importer.build(conn, header, body, mapping, {}), "open")
    again = importer.build(conn, header, body, mapping, {})
    assert again["sessions"] == [] and len(again["skipped"]) == 3


def test_http_flow_with_undo(client, conn):
    manual = repo.save_session(conn, {"date": "2025-01-01", "gi": "gi", "items": []})[0]
    r = client.post("/import", files={"file": ("notes.csv", PER_SESSION.encode("utf-8-sig"), "text/csv")},
                    follow_redirects=False)
    assert r.status_code == 303
    token = r.headers["location"].rsplit("/", 1)[1]
    page = client.get(f"/import/{token}").text
    assert "Match columns" in page and "Got tapped by" in page
    form = {f"col_{i}": k for i, k in enumerate(
        ["date", "gi", "duration", "drill", "spar_good", "spar_bad", "sub_good", "sub_bad", "notes", "injury"])}
    pv = client.post(f"/import/{token}/preview", data=form)
    assert pv.status_code == 200 and "3</b><span>sessions to import" in pv.text
    assert "Row 6" in pv.text and "kept losing my guard" in pv.text
    r = client.post(f"/import/{token}/run", data={**form, "sp_mode": "open"}, follow_redirects=False)
    assert r.status_code == 303 and "Imported%203%20sessions" in r.headers["location"]
    assert conn.execute("SELECT COUNT(*) FROM session").fetchone()[0] == 4
    assert "Undo this import" in client.get("/import").text
    # the uploaded copy is gone
    assert client.get(f"/import/{token}", follow_redirects=False).status_code == 303
    client.post("/import/undo")
    assert [r[0] for r in conn.execute("SELECT id FROM session")] == [manual]
    assert conn.execute("SELECT COUNT(*) FROM sticking_point").fetchone()[0] == 0
    assert "Undo this import" not in client.get("/import").text


def test_bad_upload_messages(client):
    r = client.post("/import", data={"pasted": ""})
    assert r.status_code == 400 and "Choose a CSV file" in r.text
    r = client.post("/import", files={"file": ("x.xlsx", b"PK\x03\x04\x00\x00", "application/octet-stream")})
    assert r.status_code == 400 and "Excel" in r.text
    r = client.post("/import", data={"pasted": "Name,Thing\na,b\n"}, follow_redirects=False)
    token = r.headers["location"].rsplit("/", 1)[1]
    pv = client.post(f"/import/{token}/preview", data={"col_0": "", "col_1": ""})
    assert pv.status_code == 400 and "which column has the date" in pv.text
    assert client.get("/import/zzz", follow_redirects=False).status_code == 303
