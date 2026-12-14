"""Dashboard: everything computed in app/analysis.py, nothing inferred beyond counting."""
from datetime import date

from fastapi import APIRouter, Depends, Request

from .. import analysis, charts, mygame, repo
from ..db import get_db
from ..web import render

router = APIRouter()


def game_for(conn, nodes, stats):
    links = [dict(r) for r in conn.execute("SELECT * FROM link")]
    links = [l for l in links if l["from_node"] in nodes and l["to_node"] in nodes]
    _, sp_all = analysis.open_sp_counts(conn, nodes)
    return mygame.build(nodes, links, stats, sp_all)


def work_next(conn, limit=10):
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes)
    return analysis.work_on_next(conn, nodes, stats, game_for(conn, nodes, stats), limit=limit)


TABS = [("overview", "Overview"), ("areas", "Moves"), ("progress", "Progress")]


@router.get("/dashboard")
def dashboard(request: Request, tab: str = "overview", conn=Depends(get_db)):
    if tab not in dict(TABS) and tab != "how":
        tab = "overview"
    today = date.today()
    nodes = repo.load_nodes(conn)
    items = analysis.load_items(conn)
    stats = analysis.node_stats(conn, nodes, items)
    game = game_for(conn, nodes, stats)
    prog = analysis.progress(conn, nodes, items, today)
    freq = analysis.frequency(conn, today)
    month_lbl = lambda m: date.fromisoformat(m + "-01").strftime("%b")
    prog_chart = charts.rate_line(
        [{"x": month_lbl(m), **p} for m, p in zip(prog["months"], prog["overall"])],
        "How often things went well, by month")
    freq_chart = charts.bars(
        [{"x": w["start"].strftime("%-d %b"), "y": w["n"],
          "tip": f'Week of {w["start"].strftime("%-d %b")}: {w["n"]} session(s), {w["hours"]} h'} for w in freq["weeks"]],
        "Sessions per week")
    sps = [dict(r) for r in conn.execute(
        """SELECT sp.*, (SELECT COUNT(*) FROM sp_occurrence o WHERE o.sticking_point_id=sp.id) n_occ
           FROM sticking_point sp WHERE status IN ('struggling','improving')
           ORDER BY status='improving', n_occ DESC, updated_at DESC""")]
    n_solved = conn.execute("SELECT COUNT(*) FROM sticking_point WHERE status='solved'").fetchone()[0]
    return render(
        request, "dashboard.html",
        work=analysis.work_on_next(conn, nodes, stats, game, today), weights=analysis.WEIGHTS,
        mult=analysis.GAME_MULTIPLIER, focuses=repo.active_focus(conn), sps=sps, n_solved=n_solved,
        rank=analysis.rankings(nodes, stats), prog=prog, prog_chart=prog_chart, month_lbl=month_lbl,
        dvs=analysis.drill_vs_spar(nodes, stats), freq=freq, freq_chart=freq_chart,
        untagged=analysis.untagged_summary(items), min_n=analysis.MIN_N, solid_n=analysis.SOLID_N,
        stale_days=analysis.STALE_DAYS, all_nodes=nodes, tab=tab, tabs=TABS,
    )
