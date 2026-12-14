"""'My game': starred positions, moves and links, plus the steps needed to connect them.

Stars are only a filter. They never change history or any rating.
"""
from collections import deque

from . import analysis, repo

MAX_HOPS = 4


def is_weak(stats_all: dict) -> bool:
    """Weak = enough data, and even the optimistic end of the 95% interval is below 50%."""
    return stats_all["rated"] >= analysis.MIN_N and stats_all["wilson"][1] < 0.5


def connecting_paths(core: set[int], links: list[dict], max_hops: int = MAX_HOPS) -> dict[tuple, list[int]]:
    """Shortest 'leads to' path between each ordered pair of core nodes (<= max_hops links)."""
    adj: dict[int, list[int]] = {}
    for l in links:
        adj.setdefault(l["from_node"], []).append(l["to_node"])
    paths = {}
    for start in core:
        prev = {start: None}
        dq = deque([(start, 0)])
        while dq:
            cur, d = dq.popleft()
            if d == max_hops:
                continue
            for nxt in adj.get(cur, []):
                if nxt in prev:
                    continue
                prev[nxt] = cur
                if nxt in core:
                    path, p = [], nxt
                    while p is not None:
                        path.append(p)
                        p = prev[p]
                    paths[(start, nxt)] = list(reversed(path))
                    continue  # don't route through another core node; it has its own paths
                dq.append((nxt, d + 1))
    return paths


def build(nodes: dict, links: list[dict], stats: dict, sp_all: dict) -> dict:
    starred = {nid for nid, n in nodes.items() if n["starred"]}
    starred_links = [l for l in links if l["starred"]]
    core = set(starred)
    for l in starred_links:
        core.update((l["from_node"], l["to_node"]))
    # a starred position counts its starred descendants as connected through the tree already
    paths = connecting_paths(core, links)
    connecting: set[int] = set()
    path_links: set[tuple[int, int]] = set()
    for path in paths.values():
        connecting.update(p for p in path if p not in core)
        path_links.update(zip(path, path[1:]))
    shown = core | connecting
    context: set[int] = set()
    for nid in list(shown):
        context.update(a for a in repo.ancestors(nodes, nid) if a not in shown)
    visible = shown | context

    flags = {}
    for nid in visible:
        s_all = stats[nid]["all"]
        flags[nid] = {
            "core": nid in core,
            "starred": nid in starred,
            "connecting": nid in connecting,
            "context": nid in context,
            "weak": nid in shown and is_weak(s_all),
            "sps": sp_all.get(nid, 0),
            "stale": nid in shown and nodes[nid]["kind"] == "move" and analysis.stale(stats[nid]["own"]),
        }
    weak_links = [l for l in links
                  if (l["starred"] or (l["from_node"], l["to_node"]) in path_links)
                  and (flags.get(l["to_node"], {}).get("weak") or flags.get(l["from_node"], {}).get("weak"))]
    return {
        "visible": visible, "core": core, "connecting": connecting, "context": context, "flags": flags,
        "starred_links": starred_links, "path_links": path_links, "weak_links": weak_links, "paths": paths,
    }
