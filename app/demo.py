"""Fill a SEPARATE database with ~3 months of made-up sessions, for trying the app out.

    python -m app.demo --data-dir ./data-demo        (locally)
    docker compose exec -u 1000 bjj python -m app.demo --data-dir /data/demo

Then start the app with BJJ_DATA_DIR pointing at that folder. Refuses to touch a
database that already has sessions in it, so it can't pollute your real log.
"""
import argparse
import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--weeks", type=int, default=13)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)

    os.environ["BJJ_DATA_DIR"] = args.data_dir
    from . import db, repo  # noqa: E402  (after BJJ_DATA_DIR is set)

    db.init_db()
    conn = db.connect()
    if conn.execute("SELECT COUNT(*) FROM session").fetchone()[0]:
        sys.exit(f"{db.db_path()} already has sessions; refusing to add demo data.")
    rnd = random.Random(args.seed)
    nodes = repo.load_nodes(conn)
    by_path = {n["path"]: nid for nid, n in nodes.items()}

    def nid(p):
        return by_path[p]

    hg = "Half guard (bottom)"
    # (path, chance it goes well in drilling, chance in sparring, chance it's used in sparring)
    game = [
        (f"{hg} > Dog fight > Get the underhook", .8, .55, .7),
        (f"{hg} > Dog fight > Come up to dog fight", .75, .45, .6),
        (f"{hg} > Dog fight > Knee grab takedown", .8, .35, .4),
        (f"{hg} > Dog fight > Shin grab roll", .7, .5, .3),
        (f"{hg} > Knee shield > Switching guard leg", .4, .3, .2),
        ("Open guard (bottom) > Guard retention > Hip escape and frame", .8, .3, .6),
        ("Closed guard (bottom) > Closed guard sweeps > Scissor sweep", .9, .6, .3),
        ("Back (top) > Back attacks > Rear naked choke", .9, .7, .3),
        ("Guard passing (top) > Pressure passes > Knee slice", .8, .5, .4),
        ("Mount (bottom) > Mount escapes > Elbow-knee escape", .7, .2, .3),
        ("Standing > Leg attacks > Single leg", .7, .4, 0),  # drilled, never used
    ]
    words_good = ["stopped their roll by posting", "got to my knees from bottom side", "hit a sweep from butterfly",
                  "kept my frames and recovered guard", "took the back off a scramble"]
    words_bad = ["kept losing my guard", "posting let them take my back", "got flattened in half guard",
                 "gassed out in the last round", "stuck under mount for ages"]
    today = date.today()
    start = today - timedelta(weeks=args.weeks)
    d = start
    ts = db.now()
    with conn:
        for path, *_ in game[:4]:
            conn.execute("UPDATE node SET starred=1 WHERE id=?", (nid(path),))
        conn.execute("UPDATE node SET starred=1 WHERE id=?", (nid("Back (top)"),))
    sessions = 0
    while d <= today:
        if d.weekday() in (0, 2, 4) and rnd.random() < 0.8 or d.weekday() == 5 and rnd.random() < 0.3:
            drilled = rnd.sample(game, k=rnd.randint(2, 3))
            items = []
            for path, pd, ps, use in drilled:
                items.append({"part": "drill", "node_id": nid(path),
                              "outcome": "good" if rnd.random() < pd else "bad" if rnd.random() < .7 else None})
            for path, pd, ps, use in game:
                if rnd.random() < use * 0.5:
                    progress = (d - start).days / max(1, (today - start).days)
                    ok = rnd.random() < min(.95, ps + 0.2 * progress)
                    items.append({"part": "spar", "node_id": nid(path), "outcome": "good" if ok else "bad"})
            if rnd.random() < .4:
                items.append({"part": "spar", "description": rnd.choice(words_good), "outcome": "good"})
            if rnd.random() < .4:
                items.append({"part": "spar", "description": rnd.choice(words_bad), "outcome": "bad"})
            if rnd.random() < .25:
                items.append({"part": "spar", "sub": 1, "outcome": rnd.choice(["good", "bad"]),
                              "node_id": nid("Back (top) > Back attacks > Rear naked choke")})
            # attach repeats to the existing sticking point, as you would when logging
            open_by_node = repo.open_sps_by_node(conn)
            open_titles = {s["title"]: s["id"] for s in repo.open_sps(conn)}
            for it in items:
                if it.get("outcome") == "bad":
                    if it.get("node_id") in open_by_node:
                        it["sp_id"] = open_by_node[it["node_id"]][0]["id"]
                    elif it.get("description") in open_titles:
                        it["sp_id"] = open_titles[it["description"]]
            repo.save_session(conn, {
                "date": d.isoformat(), "gi": rnd.choice(["gi", "nogi", "nogi"]),
                "session_type": "Open mat" if d.weekday() == 5 else "Class",
                "duration_min": rnd.choice([60, 75, 90]),
                "notes": "Demo session.", "injury_note": "Left knee a bit sore" if rnd.random() < .08 else "",
                "items": items})
            sessions += 1
        d += timedelta(days=1)
    sps = repo.open_sps(conn)
    for sp in sps[:3]:
        repo.set_sp_status(conn, sp["id"], "improving", "demo: getting there")
    if len(sps) > 4:
        repo.set_sp_status(conn, sps[4]["id"], "solved", "demo: sorted")
    for sp in sps[:2]:
        repo.start_focus(conn, sp["id"])
    with conn:
        conn.execute("INSERT INTO coach_question(node_id,question,answer,asked_at,answered_at) VALUES(?,?,?,?,?)",
                     (nid(f"{hg} > Dog fight > Knee grab takedown"), "Which knee do I grab, near or far?",
                      "Far knee, and drive your head into their chest.", ts, ts))
        conn.execute("INSERT INTO coach_question(node_id,question,asked_at) VALUES(?,?,?)",
                     (nid(f"{hg} > Knee shield > Switching guard leg"),
                      "How do I switch legs without them flattening me?", ts))
    print(f"Added {sessions} demo sessions to {db.db_path()}")


if __name__ == "__main__":
    main()
