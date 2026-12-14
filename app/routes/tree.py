"""Moves: a diagram of positions, moves and how they connect, or a sortable table.
Everything / My game. Stars only filter; they never change a number."""
from fastapi import APIRouter, Depends, Request

from .. import analysis, diagram, mygame, repo
from ..db import get_db, get_setting, set_setting
from ..web import render

router = APIRouter()


def _sub(s: dict, extra: str = "") -> str:
    """Short stat line for a diagram box: '64% · 86 logged'."""
    bits = []
    if s["rated"] >= analysis.MIN_N:
        bits.append(f"{round(s['rate'] * 100)}%")
    bits.append(f"{s['n_items']} logged" if s["n_items"] else "no data yet")
    if extra:
        bits.append(extra)
    return " · ".join(bits)


def base_data(conn):
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes)
    sp_own, sp_all = analysis.open_sp_counts(conn, nodes)
    links = [dict(r) for r in conn.execute("SELECT * FROM link")]
    links = [l for l in links if l["from_node"] in nodes and l["to_node"] in nodes]
    return nodes, stats, sp_own, sp_all, links


def _top(nodes, nid):
    anc = repo.ancestors(nodes, nid)
    return anc[-1] if anc else nid


def _dnode(nodes, stats, sp_all, nid, url=None, cls="", sub_extra="", label=None):
    n, s = nodes[nid], stats[nid]["all"]
    return {"id": nid, "label": label or n["name"], "sub": _sub(s, sub_extra), "kind": n["kind"],
            "url": url or f"/nodes/{nid}", "starred": n["starred"], "sps": sp_all.get(nid, 0),
            "rate_cls": s["cls"], "cls": cls, "title": n["path"]}


def _tree_edges(nodes, shown: set[int], links: list[dict]) -> list[dict]:
    """Parent -> child edges, except where the child is already reached by a 'leads to' link
    from inside the same parent (so a chain reads as a chain, not a fan)."""
    linked_in = defaultdict_set()
    for l in links:
        if l["from_node"] in shown and l["to_node"] in shown:
            linked_in[l["to_node"]].add(l["from_node"])
    edges = []
    for nid in shown:
        p = nodes[nid]["parent_id"]
        if p not in shown:
            continue
        siblings = set(repo.descendants(nodes, p))
        if linked_in[nid] & siblings:
            continue
        edges.append({"src": p, "dst": nid, "kind": "tree"})
    return edges


def defaultdict_set():
    from collections import defaultdict
    return defaultdict(set)


def overview_graph(nodes, stats, sp_all, links):
    """Everything: one box per position, arrows where any move in one leads into another."""
    positions = sorted([nid for nid, n in nodes.items() if n["parent_id"] is None],
                       key=lambda i: nodes[i]["name"].lower())
    counts = {}
    for l in links:
        a, b = _top(nodes, l["from_node"]), _top(nodes, l["to_node"])
        if a != b:
            counts[(a, b)] = counts.get((a, b), 0) + 1
    dn = []
    for p in positions:
        dn.append(_dnode(nodes, stats, sp_all, p, url=f"/tree?mode=diagram&pos={p}"))
    edges = [{"src": a, "dst": b, "kind": "link", "title": f"{c} link(s)"} for (a, b), c in counts.items()]
    return diagram.layout(dn, edges)


def position_graph(nodes, stats, sp_all, links, pid):
    inside = {pid, *repo.descendants(nodes, pid)}
    ext = set()
    link_edges = []
    for l in links:
        a, b = l["from_node"], l["to_node"]
        if a in inside or b in inside:
            ext.update(x for x in (a, b) if x not in inside)
            link_edges.append({"src": a, "dst": b, "kind": "link", "cls": "starred" if l["starred"] else "",
                               "title": f'{nodes[a]["name"]} leads to {nodes[b]["name"]}'})
    order = sorted(inside, key=lambda i: (nodes[i]["depth"], nodes[i]["path"].lower()))
    dn = [_dnode(nodes, stats, sp_all, i) for i in order]
    for e in sorted(ext, key=lambda i: nodes[i]["path"].lower()):
        top = _top(nodes, e)
        label = nodes[e]["name"] if top == e else f'{nodes[e]["name"]}'
        d = _dnode(nodes, stats, sp_all, e, url=f"/tree?mode=diagram&pos={top}", cls="ext", label=label)
        d["sub"] = "" if top == e else nodes[top]["name"]
        dn.append(d)
    return diagram.layout(dn, _tree_edges(nodes, inside, links) + link_edges, focus=pid)


def game_graph(nodes, stats, sp_all, links, game):
    shown = game["visible"]
    edges = _tree_edges(nodes, shown, links)
    weak_ids = {(l["from_node"], l["to_node"]) for l in game["weak_links"]}
    for l in links:
        if l["from_node"] in shown and l["to_node"] in shown:
            key = (l["from_node"], l["to_node"])
            cls = " ".join(c for c, on in (("starred", l["starred"]), ("weak", key in weak_ids),
                                           ("path", key in game["path_links"] and not l["starred"])) if on)
            edges.append({"src": key[0], "dst": key[1], "kind": "link", "cls": cls,
                          "title": f'{nodes[key[0]]["name"]} leads to {nodes[key[1]]["name"]}'})
    dn = []
    for nid in sorted(shown, key=lambda i: (nodes[i]["depth"], nodes[i]["path"].lower())):
        f = game["flags"][nid]
        cls = " ".join(c for c, on in (("weak", f["weak"]), ("connecting", f["connecting"]),
                                       ("context", f["context"]), ("stale", f["stale"])) if on)
        extra = "not drilled lately" if f["stale"] else ("connecting step" if f["connecting"] else "")
        dn.append(_dnode(nodes, stats, sp_all, nid, cls=cls, sub_extra=extra))
    return diagram.layout(dn, edges)


def table_rows(nodes, stats, sp_all, only: set[int] | None = None, game=None):
    rows = []
    for nid, n in nodes.items():
        if n["kind"] == "position" or (only is not None and nid not in only):
            continue
        s, o = stats[nid]["all"], stats[nid]["own"]
        f = game["flags"].get(nid, {}) if game else {}
        rows.append({
            "id": nid, "name": n["name"], "kind": n["kind"], "position": nodes[_top(nodes, nid)]["name"],
            "parent": nodes[n["parent_id"]]["name"] if n["parent_id"] in nodes else "",
            "drill_n": s["drill_n"], "spar_n": s["spar_n"], "rated": s["rated"], "good": s["good"],
            "rate": s["rate"] if s["rated"] >= analysis.MIN_N else None, "cls": s["cls"],
            "sps": sp_all.get(nid, 0), "last_drilled": s["last_drilled"], "starred": n["starred"],
            "stale": f.get("stale"), "weak": f.get("weak"), "connecting": f.get("connecting"),
        })
    rows.sort(key=lambda r: (r["position"].lower(), r["parent"].lower() if r["kind"] == "move" else "",
                             r["kind"] != "subposition", r["name"].lower()))
    return rows


@router.get("/tree")
def tree(request: Request, view: str = "", mode: str = "", pos: int | None = None, conn=Depends(get_db)):
    with conn:
        if view in ("all", "mine"):
            set_setting(conn, "tree_view", view)
        else:
            view = get_setting(conn, "tree_view", "all")
        if mode in ("diagram", "table"):
            set_setting(conn, "tree_mode", mode)
        else:
            mode = get_setting(conn, "tree_mode", "diagram")
    nodes, stats, sp_own, sp_all, links = base_data(conn)
    game = mygame.build(nodes, links, stats, sp_all) if view == "mine" else None
    if pos is not None and pos not in nodes:
        pos = None
    ctx = {"view": view, "mode": mode, "pos": pos, "nodes": nodes, "game": game, "min_n": analysis.MIN_N,
           "positions": sorted([n for n in nodes.values() if n["parent_id"] is None], key=lambda n: n["name"].lower())}
    if mode == "diagram":
        if view == "mine":
            g = game_graph(nodes, stats, sp_all, links, game) if game["core"] else None
            label = "My game"
        elif pos:
            g = position_graph(nodes, stats, sp_all, links, pos)
            label = nodes[pos]["name"]
        else:
            g = overview_graph(nodes, stats, sp_all, links)
            label = "All positions"
        ctx["svg"] = diagram.render(g, label) if g else None
    else:
        only = game["visible"] if game else ({pos, *repo.descendants(nodes, pos)} if pos else None)
        ctx["rows"] = table_rows(nodes, stats, sp_all, only, game)
    return render(request, "tree.html", **ctx)
