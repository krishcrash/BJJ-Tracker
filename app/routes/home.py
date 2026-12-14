"""Home screen."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from .. import repo
from .dashboard import work_next
from ..db import get_db
from ..web import render

router = APIRouter()


@router.get("/")
def home(request: Request, conn=Depends(get_db)):
    today = date.today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    week = conn.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(duration_min),0) mins FROM session WHERE date >= ?", (week_start,)).fetchone()
    recent = conn.execute("SELECT * FROM session ORDER BY date DESC, id DESC LIMIT 4").fetchall()
    open_q = conn.execute("SELECT COUNT(*) FROM coach_question WHERE answer IS NULL OR answer=''").fetchone()[0]
    n_open_sps = conn.execute(
        "SELECT COUNT(*) FROM sticking_point WHERE status IN ('struggling','improving')").fetchone()[0]
    hour = datetime.now().hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    return render(request, "home.html", greeting=greeting, week=week, recent=recent, focuses=repo.active_focus(conn),
                  open_q=open_q, n_open_sps=n_open_sps, work_next=work_next(conn, 3))


@router.get("/more")
def more(request: Request):
    return render(request, "more.html")


@router.get("/settings")
def settings(request: Request, conn=Depends(get_db)):
    from ..db import DEFAULT_SESSION_TYPES, db_path, get_setting
    counts = {k: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for k, t in
              [("sessions", "session"), ("items", "item"), ("sps", "sticking_point"), ("nodes", "node")]}
    return render(request, "settings.html", session_types=get_setting(conn, "session_types", DEFAULT_SESSION_TYPES),
                  db_path=db_path(), counts=counts)


@router.post("/settings")
def settings_save(session_types: str = Form(""), conn=Depends(get_db)):
    from ..db import set_setting
    types = []
    for line in session_types.splitlines():
        line = line.strip()[:100]
        if line and line not in types:
            types.append(line)
    if not types:
        raise repo.ValidationError("Keep at least one session type.")
    with conn:
        set_setting(conn, "session_types", types)
    return RedirectResponse("/settings?msg=Saved", status_code=303)
