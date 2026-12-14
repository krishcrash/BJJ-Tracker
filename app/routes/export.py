"""Export everything as a ZIP of CSV files."""
import csv
import io
import zipfile
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from .. import repo
from ..db import get_db
from ..web import render

router = APIRouter()

OUTCOME_LABEL = {
    ("drill", "good"): "went well", ("drill", "bad"): "struggled",
    ("spar", "good"): "went well", ("spar", "bad"): "went poorly",
}


def _csv(header: list[str], rows) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel reads UTF-8 correctly


def my_game_ids(nodes: dict) -> set[int]:
    """Starred, or under a starred position/sub-position."""
    out = set()
    for nid, n in nodes.items():
        if n["starred"] and n["active"]:
            out.add(nid)
            out.update(d for d in repo.descendants(nodes, nid))
    return out


def build_export(conn) -> bytes:
    nodes = repo.load_nodes(conn, include_inactive=True)
    game = my_game_ids(nodes)
    yn = lambda b: "yes" if b else "no"
    name = lambda nid: nodes[nid]["name"] if nid in nodes else ""
    path = lambda nid: nodes[nid]["path"] if nid in nodes else ""

    files: dict[str, bytes] = {}

    sessions = conn.execute(
        """SELECT s.*, (SELECT COUNT(*) FROM item i WHERE i.session_id=s.id AND i.part='drill') nd,
                  (SELECT COUNT(*) FROM item i WHERE i.session_id=s.id AND i.part='spar') ns
           FROM session s ORDER BY date, id""").fetchall()
    files["sessions.csv"] = _csv(
        ["session_id", "date", "gi_or_nogi", "session_type", "length_min", "notes", "injury_note",
         "items_drilled", "items_sparring", "created_at", "updated_at"],
        [(s["id"], s["date"], "gi" if s["gi"] == "gi" else "no-gi", s["session_type"], s["duration_min"], s["notes"],
          s["injury_note"], s["nd"], s["ns"], s["created_at"], s["updated_at"]) for s in sessions])

    files["injuries.csv"] = _csv(
        ["session_id", "date", "gi_or_nogi", "session_type", "injury_note"],
        [(s["id"], s["date"], "gi" if s["gi"] == "gi" else "no-gi", s["session_type"], s["injury_note"])
         for s in sessions if s["injury_note"]])

    occ: dict[int, list] = {}
    for r in conn.execute("SELECT o.item_id, sp.id, sp.title FROM sp_occurrence o JOIN sticking_point sp ON sp.id=o.sticking_point_id"):
        occ.setdefault(r[0], []).append((r[1], r[2]))
    items = conn.execute(
        """SELECT i.*, s.date, s.gi, s.session_type FROM item i JOIN session s ON s.id=i.session_id
           ORDER BY s.date, s.id, i.sort, i.id""").fetchall()
    files["items.csv"] = _csv(
        ["item_id", "session_id", "date", "gi_or_nogi", "session_type", "drilled_or_sparred", "category", "outcome",
         "move_id", "move", "move_path", "in_my_game", "own_words", "struggled_with", "note", "top_or_bottom", "goal",
         "what_it_opened_up", "sticking_point_ids", "sticking_points", "copied_from_item_id"],
        [(i["id"], i["session_id"], i["date"], "gi" if i["gi"] == "gi" else "no-gi", i["session_type"],
          "drilled" if i["part"] == "drill" else "sparred", repo.KIND_LABELS[repo.item_kind(i)],
          OUTCOME_LABEL.get((i["part"], i["outcome"]), "not rated") if not i["sub"]
          else ("landed" if i["outcome"] == "good" else "conceded"),
          i["node_id"], name(i["node_id"]), path(i["node_id"]), yn(i["node_id"] in game) if i["node_id"] else "",
          i["description"], i["struggle"], i["note"], i["side"], i["goal"], i["opened_up"],
          ";".join(str(x[0]) for x in occ.get(i["id"], [])), "; ".join(x[1] for x in occ.get(i["id"], [])),
          i["copied_from_item_id"]) for i in items])

    sps = conn.execute(
        """SELECT sp.*,
             (SELECT COUNT(*) FROM sp_occurrence o WHERE o.sticking_point_id=sp.id) n,
             (SELECT COUNT(*) FROM sp_occurrence o JOIN item i ON i.id=o.item_id WHERE o.sticking_point_id=sp.id AND i.part='drill') nd,
             (SELECT COUNT(*) FROM sp_occurrence o JOIN item i ON i.id=o.item_id WHERE o.sticking_point_id=sp.id AND i.part='spar') ns,
             (SELECT MIN(s.date) FROM sp_occurrence o JOIN item i ON i.id=o.item_id JOIN session s ON s.id=i.session_id WHERE o.sticking_point_id=sp.id) first,
             (SELECT MAX(s.date) FROM sp_occurrence o JOIN item i ON i.id=o.item_id JOIN session s ON s.id=i.session_id WHERE o.sticking_point_id=sp.id) last,
             (SELECT COUNT(*) FROM focus f WHERE f.sticking_point_id=sp.id AND f.ended_at IS NULL) foc
           FROM sticking_point sp ORDER BY sp.id""").fetchall()
    files["sticking_points.csv"] = _csv(
        ["sticking_point_id", "title", "status", "move_id", "move", "move_path", "in_my_game", "times_came_up",
         "from_drilling", "from_sparring", "first_seen", "last_seen", "current_focus", "created_at", "updated_at"],
        [(s["id"], s["title"], s["status"], s["node_id"], name(s["node_id"]), path(s["node_id"]),
          yn(s["node_id"] in game) if s["node_id"] else "", s["n"], s["nd"], s["ns"], s["first"], s["last"],
          yn(s["foc"]), s["created_at"], s["updated_at"]) for s in sps])

    files["sticking_point_history.csv"] = _csv(
        ["sticking_point_id", "title", "status", "note", "changed_at"],
        [tuple(r) for r in conn.execute(
            """SELECT l.sticking_point_id, sp.title, l.status, l.note, l.changed_at FROM sp_status_log l
               JOIN sticking_point sp ON sp.id=l.sticking_point_id ORDER BY l.changed_at, l.id""")])

    focus = conn.execute(
        """SELECT f.*, sp.title,
             (SELECT COUNT(*) FROM focus_check c WHERE c.focus_id=f.id) n,
             (SELECT COUNT(*) FROM focus_check c WHERE c.focus_id=f.id AND c.result='not_tried') nt,
             (SELECT COUNT(*) FROM focus_check c WHERE c.focus_id=f.id AND c.result='tried') t,
             (SELECT COUNT(*) FROM focus_check c WHERE c.focus_id=f.id AND c.result='worked') w
           FROM focus f JOIN sticking_point sp ON sp.id=f.sticking_point_id ORDER BY f.started_at""").fetchall()
    files["focus_history.csv"] = _csv(
        ["focus_id", "sticking_point_id", "sticking_point", "started_at", "ended_at", "active", "sessions_checked",
         "not_tried", "tried", "worked"],
        [(f["id"], f["sticking_point_id"], f["title"], f["started_at"], f["ended_at"], yn(not f["ended_at"]), f["n"],
          f["nt"], f["t"], f["w"]) for f in focus])

    files["focus_checks.csv"] = _csv(
        ["session_id", "date", "focus_id", "sticking_point", "result"],
        [(r[0], r[1], r[2], r[3], r[4].replace("_", " ")) for r in conn.execute(
            """SELECT c.session_id, s.date, c.focus_id, sp.title, c.result FROM focus_check c
               JOIN session s ON s.id=c.session_id JOIN focus f ON f.id=c.focus_id
               JOIN sticking_point sp ON sp.id=f.sticking_point_id ORDER BY s.date, c.id""")])

    files["coach_questions.csv"] = _csv(
        ["question_id", "move_id", "move", "move_path", "in_my_game", "question", "answer", "asked_at", "answered_at"],
        [(q["id"], q["node_id"], name(q["node_id"]), path(q["node_id"]), yn(q["node_id"] in game), q["question"],
          q["answer"], q["asked_at"], q["answered_at"])
         for q in conn.execute("SELECT * FROM coach_question ORDER BY asked_at, id")])

    counts: dict[int, list] = {}
    for r in conn.execute("SELECT node_id, part, outcome, COUNT(*) FROM item WHERE node_id IS NOT NULL GROUP BY 1,2,3"):
        c = counts.setdefault(r[0], [0, 0, 0, 0])
        c[0 if r[1] == "drill" else 1] += r[3]
        if r[2] == "good":
            c[2] += r[3]
        elif r[2] == "bad":
            c[3] += r[3]
    files["moves.csv"] = _csv(
        ["move_id", "type", "name", "path", "description", "gi_mode", "starred", "in_my_game", "archived",
         "merged_into_id", "from_starter_list", "times_drilled", "times_sparred", "went_well", "struggled_or_poorly"],
        [(n["id"], n["kind"], n["name"], n["path"], n["description"], n["gi_mode"], yn(n["starred"]), yn(n["id"] in game),
          yn(n["archived"]), n["merged_into_id"], yn(n["is_starter"]), *counts.get(n["id"], [0, 0, 0, 0]))
         for n in sorted(nodes.values(), key=lambda n: n["path"].lower())])

    files["links.csv"] = _csv(
        ["link_id", "from_id", "from", "from_path", "to_id", "to", "to_path", "note", "starred", "in_my_game"],
        [(l["id"], l["from_node"], name(l["from_node"]), path(l["from_node"]), l["to_node"], name(l["to_node"]),
          path(l["to_node"]), l["note"], yn(l["starred"]),
          yn(l["starred"] or (l["from_node"] in game and l["to_node"] in game)))
         for l in conn.execute("SELECT * FROM link ORDER BY id")])

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for fname, data in files.items():
            z.writestr(fname, data)
        z.writestr("README.txt", README)
    return out.getvalue()


README = """BJJ Tracker export (CSV, UTF-8)

sessions.csv                 one row per session, including notes and injury notes
items.csv                    one row per drilled or sparring item. drilled_or_sparred says which;
                             in_my_game = the move is starred or under a starred position (as of export)
injuries.csv                 just the sessions that have an injury/niggle note
sticking_points.csv          every sticking point, its status and where it came from
sticking_point_history.csv   every status change, with notes
focus_history.csv            every focus period and how often you tried it
focus_checks.csv             each after-session "did you try it?" answer
coach_questions.csv          questions for coach and answers
moves.csv                    the move tree (including archived and merged entries)
links.csv                    "leads to" links between moves
"""


@router.get("/export")
def export_page(request: Request, conn=Depends(get_db)):
    n = conn.execute("SELECT COUNT(*) FROM session").fetchone()[0]
    return render(request, "export.html", n_sessions=n)


@router.get("/export.zip")
def export_zip(conn=Depends(get_db)):
    data = build_export(conn)
    fname = f"bjj-export-{date.today().isoformat()}.zip"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})
