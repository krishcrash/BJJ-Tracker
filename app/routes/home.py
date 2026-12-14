"""Home screen."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request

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
    recent = conn.execute("SELECT * FROM session ORDER BY date DESC, id DESC LIMIT 5").fetchall()
    open_q = conn.execute("SELECT COUNT(*) FROM coach_question WHERE answer IS NULL OR answer=''").fetchone()[0]
    n_open_sps = conn.execute(
        "SELECT COUNT(*) FROM sticking_point WHERE status IN ('struggling','improving')").fetchone()[0]
    return render(request, "home.html", week=week, recent=recent, focuses=repo.active_focus(conn),
                  open_q=open_q, n_open_sps=n_open_sps, work_next=work_next(conn, 3))


@router.get("/more")
def more(request: Request):
    return render(request, "more.html")
