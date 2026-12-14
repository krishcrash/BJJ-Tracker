"""Analysis: pure-ish functions over the data. No AI, just counting.

Rules that apply everywhere:
- A "rated" item has an outcome (went well / struggled / went poorly / landed / conceded).
- Untagged items (no move linked) and unrated items are counted separately and are never
  folded into any success rate.
- Fewer than MIN_N rated items -> "not enough data": no colour, no ranking.
- Stars never change any number here; they only filter views and boost "work on next".
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta

from . import repo

MIN_N = 3          # below this: not enough data
SOLID_N = 8        # at or above this: solid
STALE_DAYS = 21    # starred move not drilled in this many days -> stale


def wilson(good: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for good/n. (0, 1) when n == 0."""
    if n == 0:
        return 0.0, 1.0
    p = good / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def confidence(n: int) -> str:
    if n < MIN_N:
        return "none"
    return "early" if n < SOLID_N else "solid"


def rate_class(good: int, n: int) -> str:
    """Colour bucket for a success rate, honest about small samples."""
    if n < MIN_N:
        return "nodata"
    lo, hi = wilson(good, n)
    if lo >= 0.5:
        return "good"
    if hi <= 0.5:
        return "bad"
    r = good / n
    return "lean-good" if r > 0.55 else "lean-bad" if r < 0.45 else "mixed"


def _blank():
    return {"n_items": 0, "drill_n": 0, "spar_n": 0, "good": 0, "bad": 0,
            "drill_good": 0, "drill_bad": 0, "spar_good": 0, "spar_bad": 0,
            "last_drilled": None, "last_sparred": None, "last_seen": None}


def _add(dst, src):
    for k in ("n_items", "drill_n", "spar_n", "good", "bad", "drill_good", "drill_bad", "spar_good", "spar_bad"):
        dst[k] += src[k]
    for k in ("last_drilled", "last_sparred", "last_seen"):
        if src[k] and (dst[k] is None or src[k] > dst[k]):
            dst[k] = src[k]


def _finish(s):
    s["rated"] = s["good"] + s["bad"]
    s["rate"] = s["good"] / s["rated"] if s["rated"] else None
    s["wilson"] = wilson(s["good"], s["rated"])
    s["conf"] = confidence(s["rated"])
    s["cls"] = rate_class(s["good"], s["rated"])
    s["spar_rated"] = s["spar_good"] + s["spar_bad"]
    s["spar_rate"] = s["spar_good"] / s["spar_rated"] if s["spar_rated"] else None
    s["drill_rated"] = s["drill_good"] + s["drill_bad"]
    s["drill_rate"] = s["drill_good"] / s["drill_rated"] if s["drill_rated"] else None
    return s


def load_items(conn, since: str | None = None) -> list[dict]:
    q = ("SELECT i.*, s.date, s.gi FROM item i JOIN session s ON s.id = i.session_id"
         + (" WHERE s.date >= ?" if since else "") + " ORDER BY s.date, i.id")
    return [dict(r) for r in conn.execute(q, (since,) if since else ())]


def node_stats(conn, nodes: dict, items: list[dict] | None = None) -> dict[int, dict]:
    """Per node: 'own' (items tagged exactly here) and 'all' (rolled up over the subtree)."""
    items = load_items(conn) if items is None else items
    own = defaultdict(_blank)
    for it in items:
        nid = it["node_id"]
        if nid is None or nid not in nodes:
            continue
        s = own[nid]
        s["n_items"] += 1
        d = it["date"]
        s["last_seen"] = max(s["last_seen"] or d, d)
        if it["part"] == "drill":
            s["drill_n"] += 1
            s["last_drilled"] = max(s["last_drilled"] or d, d)
        else:
            s["spar_n"] += 1
            s["last_sparred"] = max(s["last_sparred"] or d, d)
        if it["outcome"] in ("good", "bad"):
            s[it["outcome"]] += 1
            s[f"{it['part']}_{it['outcome']}"] += 1

    out: dict[int, dict] = {}

    def roll(nid):
        tot = _blank()
        _add(tot, own.get(nid, _blank()))
        for c in nodes[nid]["children"]:
            _add(tot, roll(c)["all"])
        out[nid] = {"own": _finish({**_blank(), **own.get(nid, _blank())}), "all": _finish(tot)}
        return out[nid]

    for r in repo.roots(nodes):
        roll(r)
    return out


def untagged_summary(items: list[dict]) -> dict:
    return {
        "total": len(items),
        "no_move": sum(1 for i in items if i["node_id"] is None),
        "unrated": sum(1 for i in items if i["outcome"] is None),
        "no_move_rated": sum(1 for i in items if i["node_id"] is None and i["outcome"]),
    }


def days_since(d: str | None, today: date | None = None) -> int | None:
    if not d:
        return None
    return ((today or date.today()) - date.fromisoformat(d)).days


def stale(stats_own: dict, today: date | None = None) -> bool:
    ds = days_since(stats_own["last_drilled"], today)
    return ds is None or ds >= STALE_DAYS


def open_sp_counts(conn, nodes: dict) -> tuple[dict[int, int], dict[int, int]]:
    """Open sticking points per node: (own, rolled up over subtree)."""
    own: dict[int, int] = defaultdict(int)
    for r in conn.execute("SELECT node_id FROM sticking_point WHERE status IN ('struggling','improving')"
                          " AND node_id IS NOT NULL"):
        if r["node_id"] in nodes:
            own[r["node_id"]] += 1
    rolled: dict[int, int] = defaultdict(int)
    for nid, n in own.items():
        rolled[nid] += n
        for a in repo.ancestors(nodes, nid):
            rolled[a] += n
    return own, rolled


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())
