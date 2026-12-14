"""Logging sessions: the log form, its JSON API, history and the after-save review."""
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import repo
from ..db import get_db, get_setting, DEFAULT_SESSION_TYPES
from ..web import render

router = APIRouter()


def picker_data(conn) -> dict:
    """Everything the move picker needs, embedded as JSON in pages that use it."""
    nodes = repo.load_nodes(conn)
    coach: dict[int, list] = {}
    for r in conn.execute("SELECT node_id, question, answer FROM coach_question ORDER BY asked_at DESC"):
        coach.setdefault(r["node_id"], []).append({"q": r["question"], "a": r["answer"]})
    order = []

    def walk(ids):
        for nid in sorted(ids, key=lambda i: nodes[i]["name"].lower()):
            order.append(nid)
            walk(nodes[nid]["children"])

    walk(repo.roots(nodes))
    return {
        "nodes": [
            {k: nodes[i][k] for k in ("id", "kind", "parent_id", "name", "description", "path", "starred",
                                      "gi_mode", "depth")}
            for i in order
        ],
        "recents": repo.recent_node_ids(conn),
        "openSps": repo.open_sps_by_node(conn),
        "coach": coach,
    }


def _session_types(conn):
    return get_setting(conn, "session_types", DEFAULT_SESSION_TYPES)


def _last_session_id(conn, exclude=None):
    row = conn.execute(
        "SELECT id FROM session WHERE id IS NOT ? ORDER BY date DESC, id DESC LIMIT 1", (exclude,)).fetchone()
    return row["id"] if row else None


@router.get("/log")
def log_new(request: Request, conn=Depends(get_db)):
    last = conn.execute("SELECT gi, session_type, duration_min FROM session ORDER BY date DESC, id DESC LIMIT 1").fetchone()
    session = {
        "id": None, "date": date.today().isoformat(),
        "gi": last["gi"] if last else "gi",
        "session_type": last["session_type"] if last else "Class",
        "duration_min": last["duration_min"] if last else 60,
        "notes": "", "injury_note": "",
    }
    return render(request, "log.html", session=session, items=[], picker=picker_data(conn),
                  session_types=_session_types(conn), last_session_id=_last_session_id(conn))


@router.get("/sessions/{sid}/edit")
def log_edit(sid: int, request: Request, conn=Depends(get_db)):
    row = conn.execute("SELECT * FROM session WHERE id=?", (sid,)).fetchone()
    if not row:
        return render(request, "error.html", status_code=404, error="Session not found.", back="/sessions")
    return render(request, "log.html", session=dict(row), items=repo.session_items(conn, sid),
                  picker=picker_data(conn), session_types=_session_types(conn),
                  last_session_id=_last_session_id(conn, exclude=sid))


def _after_save_url(conn, sid: int, new_sps: list[int], is_new: bool = True) -> str:
    """New session: review page if there are new sticking points or a focus to check in on.
    Edited session: only if it created new sticking points (don't re-ask the focus check)."""
    if not is_new and not new_sps:
        return f"/sessions/{sid}?msg=Saved"
    has_spar = conn.execute("SELECT 1 FROM item WHERE session_id=? AND part='spar'", (sid,)).fetchone()
    has_focus = conn.execute("SELECT 1 FROM focus WHERE ended_at IS NULL").fetchone()
    if new_sps or (has_spar and has_focus):
        q = ",".join(map(str, new_sps))
        return f"/sessions/{sid}/review" + (f"?new={q}" if q else "")
    return f"/sessions/{sid}?msg=Saved"


@router.post("/api/sessions")
async def api_create(request: Request, conn=Depends(get_db)):
    data = await request.json()
    sid, new_sps = repo.save_session(conn, data)
    return {"id": sid, "new_sticking_points": new_sps, "redirect": _after_save_url(conn, sid, new_sps)}


@router.put("/api/sessions/{sid}")
async def api_update(sid: int, request: Request, conn=Depends(get_db)):
    data = await request.json()
    sid, new_sps = repo.save_session(conn, data, sid)
    return {"id": sid, "new_sticking_points": new_sps, "redirect": _after_save_url(conn, sid, new_sps, is_new=False)}


@router.get("/api/sessions/{sid}")
def api_get(sid: int, conn=Depends(get_db)):
    row = conn.execute("SELECT * FROM session WHERE id=?", (sid,)).fetchone()
    if not row:
        raise repo.ValidationError("Session not found.")
    return {**dict(row), "items": repo.session_items(conn, sid)}


@router.get("/api/nodes")
def api_nodes(conn=Depends(get_db)):
    return picker_data(conn)


@router.post("/api/nodes")
async def api_node_create(request: Request, conn=Depends(get_db)):
    data = await request.json()
    with conn:
        nid = repo.create_node(conn, data.get("kind", "move"), data.get("name"), data.get("parent_id"),
                               data.get("description", ""))
    return {"id": nid, **picker_data(conn)}


@router.get("/sessions")
def session_list(request: Request, conn=Depends(get_db)):
    rows = conn.execute(
        """SELECT s.*,
             (SELECT COUNT(*) FROM item i WHERE i.session_id=s.id AND i.part='drill') AS n_drill,
             (SELECT COUNT(*) FROM item i WHERE i.session_id=s.id AND i.part='spar') AS n_spar
           FROM session s ORDER BY s.date DESC, s.id DESC""").fetchall()
    return render(request, "sessions.html", sessions=rows)


@router.get("/sessions/{sid}")
def session_detail(sid: int, request: Request, conn=Depends(get_db)):
    row = conn.execute("SELECT * FROM session WHERE id=?", (sid,)).fetchone()
    if not row:
        return render(request, "error.html", status_code=404, error="Session not found.", back="/sessions")
    nodes = repo.load_nodes(conn, include_inactive=True)
    items = repo.session_items(conn, sid)
    sps = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM sticking_point")}
    checks = conn.execute(
        """SELECT fc.result, sp.title FROM focus_check fc JOIN focus f ON f.id=fc.focus_id
           JOIN sticking_point sp ON sp.id=f.sticking_point_id WHERE fc.session_id=?""", (sid,)).fetchall()
    return render(request, "session.html", s=row, items=items, nodes=nodes, sps=sps, checks=checks)


@router.post("/sessions/{sid}/delete")
def session_delete(sid: int, conn=Depends(get_db)):
    repo.delete_session(conn, sid)
    return RedirectResponse("/sessions?msg=Session+deleted", status_code=303)


@router.get("/sessions/{sid}/review")
def review(sid: int, request: Request, new: str = "", conn=Depends(get_db)):
    s = conn.execute("SELECT * FROM session WHERE id=?", (sid,)).fetchone()
    if not s:
        return RedirectResponse("/", status_code=303)
    nodes = repo.load_nodes(conn, include_inactive=True)
    new_ids = [int(x) for x in new.split(",") if x.strip().isdigit()]
    new_sps = [dict(r) for r in (conn.execute("SELECT * FROM sticking_point WHERE id=?", (i,)).fetchone()
                                 for i in new_ids) if r]
    others = repo.open_sps(conn)
    for sp in new_sps:
        related = set([sp["node_id"]] + repo.ancestors(nodes, sp["node_id"])) if sp["node_id"] else set()
        cands = [o for o in others if o["id"] not in new_ids]
        # same move/position first, then everything else
        sp["candidates"] = sorted(cands, key=lambda o: (o["node_id"] not in related, o["title"].lower()))
    has_spar = conn.execute("SELECT 1 FROM item WHERE session_id=? AND part='spar'", (sid,)).fetchone()
    focuses = repo.active_focus(conn) if has_spar else []
    existing = {r["focus_id"]: r["result"] for r in
                conn.execute("SELECT focus_id, result FROM focus_check WHERE session_id=?", (sid,))}
    if not focuses and not any(sp["candidates"] for sp in new_sps):
        extra = f"+·+{len(new_sps)}+new+sticking+point{'s' if len(new_sps) != 1 else ''}" if new_sps else ""
        return RedirectResponse(f"/sessions/{sid}?msg=Saved{extra}", status_code=303)
    return render(request, "review.html", s=s, new_sps=new_sps, focuses=focuses, existing=existing, nodes=nodes)


@router.post("/sessions/{sid}/review")
async def review_save(sid: int, request: Request, conn=Depends(get_db)):
    form = await request.form()
    for key, value in form.items():
        if key.startswith("same_") and value and value != "new":
            repo.merge_sps(conn, int(key[5:]), int(value))
        elif key.startswith("focus_") and value:
            repo.record_focus_check(conn, sid, int(key[6:]), value)
    return RedirectResponse("/?msg=Session+saved", status_code=303)
