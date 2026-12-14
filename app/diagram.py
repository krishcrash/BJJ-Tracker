"""Server-side layered ("left to right flow") layout for the move diagram, rendered as SVG.

A small Sugiyama-style layout: break cycles, rank by longest path, add dummy points for
long edges, reduce crossings with barycenter sweeps, then place columns and draw curves.
No JS library needed; diagram.js only adds pan and zoom.
"""
from __future__ import annotations

from collections import defaultdict, deque

from markupsafe import Markup, escape

NODE_W = 156
GAP_X = 48
GAP_Y = 14
PAD = 16
LINE_H = 15


def _wrap(text: str, width: int = 19, max_lines: int = 2) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + (1 if cur else 0) <= width:
            cur = f"{cur} {w}".strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: width - 1].rstrip() + "…"
    return [l if len(l) <= width + 2 else l[: width] + "…" for l in lines] or [""]


def layout(nodes: list[dict], edges: list[dict], focus=None) -> dict:
    """nodes: [{id, label, sub, ...}]  edges: [{src, dst, kind, cls}] -> positioned graph."""
    ids = [n["id"] for n in nodes]
    byid = {n["id"]: dict(n) for n in nodes}
    edges = [e for e in edges if e["src"] in byid and e["dst"] in byid and e["src"] != e["dst"]]
    order_hint = {nid: i for i, nid in enumerate(ids)}

    # 1. break cycles (DFS; edges back to an ancestor on the stack are reversed for ranking)
    out = defaultdict(list)
    for i, e in enumerate(edges):
        out[e["src"]].append((e["dst"], i))
    state, reversed_edges = {}, set()

    def dfs(u):
        state[u] = 1
        for v, i in out[u]:
            if state.get(v) == 1:
                reversed_edges.add(i)
            elif v not in state:
                dfs(v)
        state[u] = 2

    for nid in ids:
        if nid not in state:
            dfs(nid)
    dag = []
    for i, e in enumerate(edges):
        a, b = (e["dst"], e["src"]) if i in reversed_edges else (e["src"], e["dst"])
        dag.append((a, b, i))

    # 2. rank = longest path from a source
    preds, succs = defaultdict(list), defaultdict(list)
    for a, b, _ in dag:
        succs[a].append(b)
        preds[b].append(a)
    indeg = {nid: len(preds[nid]) for nid in ids}
    rank = {nid: 0 for nid in ids}
    q = deque(sorted([n for n in ids if indeg[n] == 0], key=order_hint.get))
    while q:
        u = q.popleft()
        for v in succs[u]:
            rank[v] = max(rank[v], rank[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    # pull pure sources right, next to the first thing they lead to (keeps external starts close)
    for nid in ids:
        if not preds[nid] and succs[nid]:
            rank[nid] = max(rank[nid], min(rank[s] for s in succs[nid]) - 1)

    # 3. dummy points for edges that span several ranks
    layers: dict[int, list] = defaultdict(list)
    isolated = {n for n in ids if not preds[n] and not succs[n]}
    for nid in sorted(ids, key=lambda n: (rank[n], n in isolated, order_hint[n])):
        layers[rank[nid]].append(nid)
    chains = {}  # edge index -> list of ids along it (in dag direction)
    dummy_seq = 0
    lpreds, lsuccs = defaultdict(list), defaultdict(list)
    for a, b, i in dag:
        chain = [a]
        for r in range(rank[a] + 1, rank[b]):
            dummy_seq += 1
            d = ("d", dummy_seq)
            rank[d] = r
            layers[r].append(d)
            chain.append(d)
        chain.append(b)
        for x, y in zip(chain, chain[1:]):
            lsuccs[x].append(y)
            lpreds[y].append(x)
        chains[i] = chain

    # 4. crossing reduction: barycenter sweeps
    n_ranks = max(layers) + 1 if layers else 0
    pos = {}

    def reindex(r):
        for k, v in enumerate(layers[r]):
            pos[v] = k

    for r in range(n_ranks):
        reindex(r)
    for it in range(8):
        rng = range(1, n_ranks) if it % 2 == 0 else range(n_ranks - 2, -1, -1)
        for r in rng:
            nb = lpreds if it % 2 == 0 else lsuccs

            def bary(v):
                ps = [pos[u] for u in nb[v]]
                return sum(ps) / len(ps) if ps else pos[v]

            layers[r].sort(key=lambda v: (bary(v), pos[v]))
            reindex(r)

    # 5. sizes and coordinates
    for n in byid.values():
        n["lines"] = _wrap(n["label"])
        n["h"] = 18 + LINE_H * len(n["lines"]) + (14 if n.get("sub") else 0)
        n["w"] = NODE_W

    def size(v):
        return byid[v]["h"] if v in byid else 6

    y = {}
    for r in range(n_ranks):
        cur = 0.0
        for v in layers[r]:
            y[v] = cur + size(v) / 2
            cur += size(v) + GAP_Y

    def settle(r, nb):
        desired = []
        for v in layers[r]:
            ys = [y[u] for u in nb[v]]
            desired.append(sum(ys) / len(ys) if ys else y[v])
        new = []
        for k, v in enumerate(layers[r]):
            want = desired[k]
            if k:
                prev = layers[r][k - 1]
                want = max(want, new[-1] + size(prev) / 2 + GAP_Y + size(v) / 2)
            new.append(want)
        # shift the column up so it sits around what it connects to, keeping its spacing
        shift = sum(d - n for d, n in zip(desired, new)) / len(new) if new else 0
        shift = min(shift, 0) if shift < 0 else 0
        for k, v in enumerate(layers[r]):
            y[v] = new[k] + shift

    for _ in range(3):
        for r in range(1, n_ranks):
            settle(r, lpreds)
        for r in range(n_ranks - 2, -1, -1):
            settle(r, lsuccs)
    top = min((y[v] - size(v) / 2 for v in y), default=0)
    for v in y:
        y[v] += PAD - top
    x = {v: PAD + rank[v] * (NODE_W + GAP_X) for v in y}

    placed = []
    for nid in ids:
        n = byid[nid]
        n["x"], n["y"] = x[nid], y[nid] - n["h"] / 2
        placed.append(n)
    paths = []
    for i, e in enumerate(edges):
        chain = chains[i]
        pts = []
        for k, v in enumerate(chain):
            if v in byid:
                # leave from the right edge, arrive at the left edge
                px = x[v] + (NODE_W if k == 0 else 0)
                pts.append((px, y[v]))
            else:
                pts.append((x[v] + NODE_W / 2, y[v]))
        if i in reversed_edges:
            pts = list(reversed(pts))
            # it runs right-to-left: route it from the source's left side to the target's right side
            pts[0] = (x[e["src"]], y[e["src"]])
            pts[-1] = (x[e["dst"]] + NODE_W, y[e["dst"]])
        d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            c = max(24.0, abs(x2 - x1) / 2)
            sgn = 1 if x2 >= x1 else -1
            d += f" C{x1 + c * sgn:.1f},{y1:.1f} {x2 - c * sgn:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
        paths.append({**e, "d": d})
    width = max((x[v] + NODE_W for v in x), default=0) + PAD
    height = max((y[v] + size(v) / 2 for v in y), default=0) + PAD
    # where the initial (zoomed-in) view should centre: the focus node, else the busiest first-column node
    if focus not in byid:
        first = [n for n in ids if rank[n] == min(rank[i] for i in ids)] if ids else []
        degree = lambda n: len(preds[n]) + len(succs[n])
        focus = max(first, key=degree) if first else None
    fy = y[focus] if focus is not None else height / 2
    fx = x[focus] if focus is not None else 0
    return {"nodes": placed, "edges": paths, "width": width, "height": height, "fx": fx, "fy": fy}


STAR = ("M0,-5.5 L1.6,-1.8 5.4,-1.6 2.5,1 3.4,4.9 0,2.8 -3.4,4.9 -2.5,1 -5.4,-1.6 -1.6,-1.8Z")


def render(g: dict, label: str) -> Markup:
    """SVG for a layout() result. Node dicts may carry: url, cls, kind, starred, sps, sub, title."""
    parts = [
        f'<svg class="diagram" viewBox="0 0 {g["width"]:.0f} {g["height"]:.0f}" width="{g["width"]:.0f}" '
        f'height="{g["height"]:.0f}" data-fx="{g.get("fx", 0):.0f}" data-fy="{g.get("fy", 0):.0f}" '
        f'role="img" aria-label="{escape(label)}">',
        '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,1 L9,5 L0,9 z" class="arr"/></marker>'
        '<marker id="arr-bad" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,1 L9,5 L0,9 z" class="arr-bad"/></marker></defs>',
    ]
    for e in g["edges"]:
        cls = f'de de-{e["kind"]} {e.get("cls", "")}'
        marker = ""
        if e["kind"] == "link":
            marker = ' marker-end="url(#arr-bad)"' if "weak" in e.get("cls", "") else ' marker-end="url(#arr)"'
        parts.append(f'<path class="{cls}" d="{e["d"]}"{marker}><title>{escape(e.get("title", ""))}</title></path>')
    for n in g["nodes"]:
        x, y, w, h = n["x"], n["y"], n["w"], n["h"]
        cls = f'dn dn-{n.get("kind", "move")} {n.get("cls", "")}'
        parts.append(f'<a class="{cls}" href="{escape(n.get("url", "#"))}"><g transform="translate({x:.1f},{y:.1f})">'
                     f'<title>{escape(n.get("title", n["label"]))}</title>'
                     f'<rect class="dn-box" width="{w}" height="{h}" rx="10"/>'
                     f'<rect class="dn-rate r-{escape(n.get("rate_cls", "nodata"))}" x="0" y="0" width="4" height="{h}" rx="2"/>')
        ty = 9 + LINE_H - 3
        for line in n["lines"]:
            parts.append(f'<text class="dn-label" x="14" y="{ty}">{escape(line)}</text>')
            ty += LINE_H
        if n.get("sub"):
            parts.append(f'<text class="dn-sub" x="14" y="{ty + 1}">{escape(n["sub"])}</text>')
        bx = w - 12
        if n.get("starred"):
            parts.append(f'<path class="dn-star" transform="translate({bx},12)" d="{STAR}"/>')
            bx -= 14
        if n.get("sps"):
            parts.append(f'<circle class="dn-sp" cx="{bx}" cy="12" r="4"><title>{n["sps"]} open sticking point(s)</title></circle>')
        parts.append("</g></a>")
    parts.append("</svg>")
    return Markup("".join(parts))
