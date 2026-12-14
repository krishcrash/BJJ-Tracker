from datetime import date, timedelta

from app import analysis, repo
from conftest import example_session, node_id

KNEE = "Half guard (bottom) > Dog fight > Knee grab takedown"
SHIN = "Half guard (bottom) > Dog fight > Shin grab roll"


def test_wilson_and_thresholds():
    lo, hi = analysis.wilson(1, 1)
    assert lo < 0.25  # a single success says little
    assert analysis.rate_class(2, 2) == "nodata"
    assert analysis.rate_class(10, 10) == "good"
    assert analysis.rate_class(0, 6) == "bad"
    assert analysis.rate_class(2, 4) == "mixed"
    assert analysis.confidence(2) == "none" and analysis.confidence(5) == "early" and analysis.confidence(8) == "solid"


def _log(client, d, items):
    r = client.post("/api/sessions", json={"date": d, "gi": "gi", "session_type": "Class", "duration_min": 60,
                                           "items": items})
    assert r.status_code == 200, r.text


def test_rankings_need_data_and_ignore_untagged(client, conn):
    knee, shin = node_id(conn, KNEE), node_id(conn, SHIN)
    today = date.today()
    # knee: 1/1 (lucky); shin: 9/10 (solid); lots of untagged "went well" items
    _log(client, (today - timedelta(days=3)).isoformat(), [{"part": "spar", "node_id": knee, "outcome": "good"}])
    for i in range(10):
        _log(client, (today - timedelta(days=i)).isoformat(), [
            {"part": "spar", "node_id": shin, "outcome": "good" if i else "bad"},
            {"part": "spar", "description": "random scramble", "outcome": "good"}])
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes)
    rank = analysis.rankings(nodes, stats)
    ids = [nid for nid, _ in rank["strongest"]]
    assert shin in ids and knee not in ids  # 1/1 doesn't qualify
    assert rank["thin"] >= 1
    assert stats[shin]["all"]["rated"] == 10  # untagged items not counted
    u = analysis.untagged_summary(analysis.load_items(conn))
    assert u["no_move"] == 10 and u["total"] == 21


def test_work_on_next_explains_itself(client, conn):
    client.post("/api/sessions", json=example_session(conn, date=date.today().isoformat()))
    sp = conn.execute("SELECT id FROM sticking_point WHERE title='kept losing my guard'").fetchone()[0]
    client.post(f"/sticking/{sp}/focus")
    knee = node_id(conn, KNEE)
    client.post(f"/nodes/{knee}/star")
    work = client.get("/dashboard")
    assert work.status_code == 200
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes)
    from app.routes.dashboard import game_for
    w = analysis.work_on_next(conn, nodes, stats, game_for(conn, nodes, stats))
    assert w[0]["title"] == "kept losing my guard"  # no move linked: focus + struggling + recent = 8
    assert w[0]["score"] == 8
    assert {r["key"] for r in w[0]["reasons"]} == {"focus", "sp_struggling", "sp_recent"}
    assert "kept losing my guard" in work.text
    assert "Work on next: scoring" in client.get("/dashboard?tab=how").text
    for tab in ("areas", "progress"):
        assert client.get(f"/dashboard?tab={tab}").status_code == 200
    # sticking points on a move are folded into that move's entry
    switch = [x for x in w if x["title"] == "Switching guard leg"][0]
    assert any("switching my guard leg while keeping" in r["label"] for r in switch["reasons"])
    assert "kept losing my guard" in client.get("/").text


def test_drill_vs_spar_flags(client, conn):
    knee, shin = node_id(conn, KNEE), node_id(conn, SHIN)
    for d in ("2026-11-01", "2026-11-02", "2026-11-03"):
        _log(client, d, [{"part": "drill", "node_id": knee, "outcome": "good"}])
    for d in ("2026-11-04", "2026-11-05", "2026-11-06", "2026-11-07"):
        _log(client, d, [{"part": "spar", "node_id": shin, "outcome": "bad"}])
    nodes = repo.load_nodes(conn)
    dvs = analysis.drill_vs_spar(nodes, analysis.node_stats(conn, nodes))
    flags = {r["node"]["id"]: r["flags"] for r in dvs["flagged"]}
    assert flags[knee] == ["never used in sparring"]
    assert flags[shin] == ["fails in sparring"]


def test_frequency_and_progress(client, conn):
    today = date.today()
    for i in range(6):
        _log(client, (today - timedelta(days=i * 3)).isoformat(),
             [{"part": "drill", "node_id": node_id(conn, KNEE), "outcome": "good"}])
    f = analysis.frequency(conn, today)
    assert f["total"] == 6 and f["hours"] == 6.0 and sum(w["n"] for w in f["weeks"]) == 6
    nodes = repo.load_nodes(conn)
    p = analysis.progress(conn, nodes, analysis.load_items(conn), today)
    assert 4 <= len(p["months"]) <= 12 and p["months"][-1] == today.isoformat()[:7]
    assert client.get("/dashboard").status_code == 200


def test_empty_dashboard(client):
    r = client.get("/dashboard")
    assert r.status_code == 200 and "Nothing stands out yet" in r.text
