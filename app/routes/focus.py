"""Current focus (max 2) and focus history."""
from fastapi import APIRouter, Depends, Form, Request

from .. import repo
from ..db import get_db
from ..web import render
from .sticking import _redirect, _safe

router = APIRouter()


@router.get("/focus")
def focus_page(request: Request, conn=Depends(get_db)):
    hist = [dict(r) for r in conn.execute(
        """SELECT f.*, sp.title, sp.status FROM focus f JOIN sticking_point sp ON sp.id=f.sticking_point_id
           ORDER BY f.ended_at IS NOT NULL, f.started_at DESC""")]
    for f in hist:
        counts = {k: 0 for k in repo.FOCUS_RESULTS}
        for c in conn.execute("SELECT result, COUNT(*) n FROM focus_check WHERE focus_id=? GROUP BY result", (f["id"],)):
            counts[c["result"]] = c["n"]
        f["counts"] = counts
        f["checks"] = sum(counts.values())
    candidates = [s for s in repo.open_sps(conn)
                  if not any(f["sticking_point_id"] == s["id"] and not f["ended_at"] for f in hist)]
    active = [f for f in hist if not f["ended_at"]]
    return render(request, "focus.html", hist=hist, active=active, candidates=candidates, max_focus=repo.MAX_FOCUS)


@router.post("/focus/{fid}/end")
def focus_end(fid: int, back: str = Form(""), conn=Depends(get_db)):
    repo.end_focus(conn, fid)
    return _redirect(_safe(back, "/focus"), "Focus ended (kept in history)")
