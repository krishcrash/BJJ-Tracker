"""Sticking points: list, detail with full history, status changes, merge, focus."""
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from .. import repo
from ..db import get_db, now
from ..web import render
from .sessions import picker_data

router = APIRouter()


def _safe(back: str, default: str) -> str:
    return back if back and back.startswith("/") and not back.startswith("//") else default


def _redirect(url: str, msg: str):
    sep = "&" if "?" in url.split("#")[0] else "?"
    base, _, frag = url.partition("#")
    return RedirectResponse(f"{base}{sep}msg={quote_plus(msg)}" + (f"#{frag}" if frag else ""), status_code=303)


def _sp_rows(conn, where: str = "", args=()):
    return [dict(r) for r in conn.execute(
        f"""SELECT sp.*,
              (SELECT COUNT(*) FROM sp_occurrence o WHERE o.sticking_point_id = sp.id) AS n_occ,
              (SELECT MAX(s.date) FROM sp_occurrence o JOIN item i ON i.id=o.item_id JOIN session s ON s.id=i.session_id
                 WHERE o.sticking_point_id = sp.id) AS last_seen,
              (SELECT f.id FROM focus f WHERE f.sticking_point_id = sp.id AND f.ended_at IS NULL) AS focus_id
            FROM sticking_point sp {where}
            ORDER BY CASE sp.status WHEN 'struggling' THEN 0 WHEN 'improving' THEN 1 ELSE 2 END,
                     last_seen DESC, sp.updated_at DESC""", args)]


@router.get("/sticking")
def sp_list(request: Request, conn=Depends(get_db)):
    nodes = repo.load_nodes(conn, include_inactive=True)
    rows = _sp_rows(conn)
    return render(request, "sticking_list.html", sps=rows, nodes=nodes,
                  n_focus=sum(1 for r in rows if r["focus_id"]), max_focus=repo.MAX_FOCUS)


@router.get("/sticking/{sp_id}")
def sp_detail(sp_id: int, request: Request, conn=Depends(get_db)):
    rows = _sp_rows(conn, "WHERE sp.id = ?", (sp_id,))
    if not rows:
        return render(request, "error.html", status_code=404, error="Sticking point not found (it may have been merged).",
                      back="/sticking")
    sp = rows[0]
    nodes = repo.load_nodes(conn, include_inactive=True)
    history = conn.execute("SELECT * FROM sp_status_log WHERE sticking_point_id=? ORDER BY changed_at DESC, id DESC",
                           (sp_id,)).fetchall()
    occurrences = [dict(r) for r in conn.execute(
        """SELECT i.*, s.date, s.id AS sid FROM sp_occurrence o JOIN item i ON i.id=o.item_id
           JOIN session s ON s.id=i.session_id WHERE o.sticking_point_id=? ORDER BY s.date DESC, i.id DESC""", (sp_id,))]
    focus_hist = [dict(r) for r in conn.execute(
        "SELECT * FROM focus WHERE sticking_point_id=? ORDER BY started_at DESC", (sp_id,))]
    for f in focus_hist:
        f["checks"] = conn.execute(
            """SELECT fc.result, s.date FROM focus_check fc JOIN session s ON s.id=fc.session_id
               WHERE fc.focus_id=? ORDER BY s.date""", (f["id"],)).fetchall()
    others = [o for o in repo.open_sps(conn) if o["id"] != sp_id]
    questions = conn.execute("SELECT * FROM coach_question WHERE node_id=? ORDER BY asked_at DESC",
                             (sp["node_id"],)).fetchall() if sp["node_id"] else []
    n_focus = conn.execute("SELECT COUNT(*) FROM focus WHERE ended_at IS NULL").fetchone()[0]
    return render(request, "sticking.html", sp=sp, nodes=nodes, history=history, occurrences=occurrences,
                  focus_hist=focus_hist, others=others, questions=questions, n_focus=n_focus,
                  max_focus=repo.MAX_FOCUS, picker=picker_data(conn))


@router.post("/sticking/{sp_id}/status")
def sp_status(sp_id: int, status: str = Form(...), note: str = Form(""), back: str = Form(""), conn=Depends(get_db)):
    cur = conn.execute("SELECT status FROM sticking_point WHERE id=?", (sp_id,)).fetchone()
    if not cur:
        raise repo.ValidationError("Sticking point not found.")
    if cur["status"] != status or note.strip():
        repo.set_sp_status(conn, sp_id, status, note)
    return _redirect(_safe(back, f"/sticking/{sp_id}"), f"Marked {status}")


@router.post("/sticking/{sp_id}/edit")
def sp_edit(sp_id: int, title: str = Form(...), node_id: str = Form(""), conn=Depends(get_db)):
    title = title.strip()[:200]
    if not title:
        raise repo.ValidationError("A title is required.")
    nid = repo.resolve_node(conn, node_id) if node_id else None
    with conn:
        conn.execute("UPDATE sticking_point SET title=?, node_id=?, updated_at=? WHERE id=?", (title, nid, now(), sp_id))
    return _redirect(f"/sticking/{sp_id}", "Saved")


@router.post("/sticking/{sp_id}/merge")
def sp_merge(sp_id: int, target_id: int = Form(...), conn=Depends(get_db)):
    repo.merge_sps(conn, sp_id, target_id)
    return _redirect(f"/sticking/{target_id}", "Merged")


@router.post("/sticking/{sp_id}/focus")
def sp_focus(sp_id: int, back: str = Form(""), conn=Depends(get_db)):
    repo.start_focus(conn, sp_id)
    return _redirect(_safe(back, f"/sticking/{sp_id}"), "Now one of your focus points")
