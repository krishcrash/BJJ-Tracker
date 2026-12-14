"""The move tree: Everything / My game."""
import math

from fastapi import APIRouter, Depends, Request

from .. import analysis, mygame, repo
from ..db import get_db
from ..web import render

router = APIRouter()


def tree_context(conn, view: str = "all") -> dict:
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes)
    sp_own, sp_all = analysis.open_sp_counts(conn, nodes)
    max_n = max([s["all"]["n_items"] for s in stats.values()] + [1])
    info = {}
    for nid, n in nodes.items():
        s = stats[nid]["all"]
        info[nid] = {
            "s": s,
            "data_w": round(100 * math.log1p(s["n_items"]) / math.log1p(max_n)) if s["n_items"] else 0,
            "sps": sp_all.get(nid, 0),
            "stale": n["kind"] == "move" and analysis.stale(stats[nid]["own"]),
        }
    links = [dict(r) for r in conn.execute("SELECT * FROM link")]
    links = [l for l in links if l["from_node"] in nodes and l["to_node"] in nodes]
    visible = None
    game = None
    if view == "mine":
        game = mygame.build(nodes, links, stats, sp_all)
        visible = game["visible"]
    roots = [r for r in repo.roots(nodes) if visible is None or r in visible]
    roots.sort(key=lambda i: nodes[i]["name"].lower())
    for n in nodes.values():
        n["children_sorted"] = sorted(
            [c for c in n["children"] if visible is None or c in visible], key=lambda i: nodes[i]["name"].lower())
    links_from: dict[int, list] = {}
    for l in links:
        if visible is None or (l["from_node"] in visible and l["to_node"] in visible):
            links_from.setdefault(l["from_node"], []).append(l)
    return {"nodes": nodes, "info": info, "roots": roots, "links_from": links_from, "view": view, "game": game,
            "min_n": analysis.MIN_N}


@router.get("/tree")
def tree(request: Request, view: str = "", conn=Depends(get_db)):
    from ..db import get_setting, set_setting
    if view not in ("all", "mine"):
        view = get_setting(conn, "tree_view", "all")
    else:
        with conn:
            set_setting(conn, "tree_view", view)
    return render(request, "tree.html", **tree_context(conn, view))
