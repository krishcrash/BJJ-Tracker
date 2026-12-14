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


# ---------------------------------------------------------------- dashboard

# "Work on next" scoring. Every point is shown next to the item, and this table is
# printed on the dashboard under "How it's calculated".
WEIGHTS = {
    "focus": (4, "current focus that hasn't worked yet"),
    "sp_struggling": (3, "open sticking point: still struggling"),
    "sp_improving": (1, "open sticking point: improving"),
    "sp_recent": (1, "sticking point came up in the last 30 days"),
    "weak_in_game": (3, "clearly struggling, and part of my game"),
    "weak": (2, "clearly struggling (enough data, even the best case is under 50%)"),
    "stale_starred": (2, f"part of my game but not drilled in {STALE_DAYS}+ days"),
    "drill_not_used": (1, "drilled 3+ times but never used in sparring"),
    "spar_failing": (1, "fails in sparring (under 40% with 4+ tries)"),
}
GAME_MULTIPLIER = 1.5
RECENT_DAYS = 30


def in_game_set(nodes: dict, game: dict | None) -> set[int]:
    """Nodes that count as 'my game': starred, under something starred, or a connecting step."""
    out = set(game["core"] | game["connecting"]) if game else set()
    for nid, n in nodes.items():
        if n["starred"]:
            out.add(nid)
            out.update(repo.descendants(nodes, nid))
    return out


def work_on_next(conn, nodes, stats, game, today: date | None = None, limit: int = 10) -> list[dict]:
    """One entry per move/position (its own reasons + its most pressing open sticking point),
    plus one entry per sticking point that isn't linked to a move."""
    from .mygame import is_weak
    today = today or date.today()
    recent_cut = (today - timedelta(days=RECENT_DAYS)).isoformat()
    in_game = in_game_set(nodes, game)

    # sticking point reasons
    active_focus = {f["sticking_point_id"]: f for f in repo.active_focus(conn)}
    sp_entries = []
    for sp in repo.open_sps(conn):
        reasons = []
        f = active_focus.get(sp["id"])
        if f and f["counts"]["worked"] == 0:
            reasons.append(("focus", WEIGHTS["focus"][0]))
        key = "sp_struggling" if sp["status"] == "struggling" else "sp_improving"
        reasons.append((key, WEIGHTS[key][0]))
        last = conn.execute(
            """SELECT MAX(s.date) FROM sp_occurrence o JOIN item i ON i.id=o.item_id JOIN session s ON s.id=i.session_id
               WHERE o.sticking_point_id=?""", (sp["id"],)).fetchone()[0]
        if last and last >= recent_cut:
            reasons.append(("sp_recent", WEIGHTS["sp_recent"][0]))
        sp_entries.append((sp, reasons))
    best_sp: dict[int, tuple] = {}
    loose = []
    for sp, reasons in sp_entries:
        nid = sp["node_id"]
        if nid in nodes:
            if nid not in best_sp or sum(p for _, p in reasons) > sum(p for _, p in best_sp[nid][1]):
                best_sp[nid] = (sp, reasons)
        else:
            loose.append((sp, reasons))
    n_open = defaultdict(int)
    for sp, _ in sp_entries:
        n_open[sp["node_id"]] += 1

    # move / position reasons
    weak = {nid for nid in nodes if is_weak(stats[nid]["all"])}
    out = []

    def entry(title, url, kind, reasons, node_id, extra=None):
        base = sum(p for _, p, _ in reasons)
        mult = bool(node_id) and node_id in in_game
        rs = [{"key": k, "label": label, "pts": p} for k, p, label in reasons]
        if mult:
            rs.append({"key": "game", "label": f"part of my game (×{GAME_MULTIPLIER})", "pts": None})
        out.append({"title": title, "url": url, "kind": kind, "score": round(base * (GAME_MULTIPLIER if mult else 1), 1),
                    "reasons": rs, "node_id": node_id, "extra": extra})

    for nid, n in nodes.items():
        reasons = []
        s_all, s_own = stats[nid]["all"], stats[nid]["own"]
        # report weakness at the most specific level only
        if nid in weak and not any(d in weak for d in repo.descendants(nodes, nid)):
            k = "weak_in_game" if nid in in_game else "weak"
            reasons.append((k, WEIGHTS[k][0], WEIGHTS[k][1]))
        if n["kind"] == "move" and n["starred"] and stale(s_own, today):
            reasons.append(("stale_starred", WEIGHTS["stale_starred"][0], WEIGHTS["stale_starred"][1]))
        if s_own["drill_n"] >= 3 and s_own["spar_n"] == 0:
            reasons.append(("drill_not_used", WEIGHTS["drill_not_used"][0], WEIGHTS["drill_not_used"][1]))
        if s_own["spar_rated"] >= 4 and s_own["spar_rate"] < 0.4:
            reasons.append(("spar_failing", WEIGHTS["spar_failing"][0], WEIGHTS["spar_failing"][1]))
        extra = None
        if nid in best_sp:
            sp, sp_reasons = best_sp[nid]
            named = sp["title"].strip().lower() != n["name"].strip().lower()
            for k, p in sp_reasons:
                label = WEIGHTS[k][1] + (f' – "{sp["title"]}"' if named and k != "sp_recent" else "")
                reasons.append((k, p, label))
            if n_open[nid] > 1:
                extra = f"{n_open[nid]} open sticking points here"
        if reasons:
            entry(n["name"], f"/nodes/{nid}", n["kind"].replace("subposition", "sub-position"), reasons, nid, extra)

    for sp, sp_reasons in loose:
        entry(sp["title"], f"/sticking/{sp['id']}", "sticking point (no move linked)",
              [(k, p, WEIGHTS[k][1]) for k, p in sp_reasons], None)

    out.sort(key=lambda w: (-w["score"], w["title"].lower()))
    return out[:limit]


def rankings(nodes, stats, k: int = 5) -> dict:
    """Strongest and weakest areas, only among those with enough rated data."""
    cands = [(nid, stats[nid]["all"]) for nid, n in nodes.items()
             if n["kind"] != "position" and stats[nid]["all"]["rated"] >= MIN_N]
    strongest = sorted(cands, key=lambda c: (-c[1]["wilson"][0], -c[1]["rated"]))[:k]
    strong_ids = {c[0] for c in strongest}
    weakest = [c for c in sorted(cands, key=lambda c: (c[1]["wilson"][1], -c[1]["rated"])) if c[0] not in strong_ids][:k]
    positions = sorted([(nid, stats[nid]["all"]) for nid, n in nodes.items()
                        if n["kind"] == "position" and stats[nid]["all"]["rated"] >= MIN_N],
                       key=lambda c: -c[1]["wilson"][0])
    thin = sum(1 for nid, n in nodes.items() if 0 < stats[nid]["all"]["rated"] < MIN_N and n["kind"] != "position")
    return {"strongest": strongest, "weakest": weakest, "positions": positions, "thin": thin}


def months_back(today: date, n: int) -> list[str]:
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def progress(conn, nodes, items, today: date | None = None, n_months: int = 12) -> dict:
    today = today or date.today()
    months = months_back(today, n_months)
    overall = {m: [0, 0] for m in months}
    top_of = {}
    for nid in nodes:
        anc = repo.ancestors(nodes, nid)
        top_of[nid] = anc[-1] if anc else nid
    per_pos: dict[int, dict] = defaultdict(lambda: {m: [0, 0] for m in months})
    for it in items:
        m = it["date"][:7]
        if m not in overall or it["outcome"] not in ("good", "bad"):
            continue
        g = 1 if it["outcome"] == "good" else 0
        overall[m][0] += g
        overall[m][1] += 1
        if it["node_id"] in top_of:
            cell = per_pos[top_of[it["node_id"]]][m]
            cell[0] += g
            cell[1] += 1

    def pt(g, n):
        return {"good": g, "n": n, "rate": g / n if n >= MIN_N else None, "cls": rate_class(g, n)}

    opened = {m: 0 for m in months}
    solved = {m: 0 for m in months}
    for r in conn.execute("SELECT created_at FROM sticking_point"):
        if r[0][:7] in opened:
            opened[r[0][:7]] += 1
    for r in conn.execute(
            """SELECT l.sticking_point_id, MIN(l.changed_at) FROM sp_status_log l
               JOIN sticking_point sp ON sp.id=l.sticking_point_id
               WHERE l.status='solved' AND sp.status='solved' GROUP BY l.sticking_point_id"""):
        if r[1][:7] in solved:
            solved[r[1][:7]] += 1
    # start at the first month with any data (but always show at least 4 months)
    first = next((i for i, m in enumerate(months) if overall[m][1] or opened[m]), len(months))
    months = months[min(first, len(months) - 4):]
    rows = []
    for pid, cells in per_pos.items():
        if sum(c[1] for c in cells.values()) >= MIN_N:
            rows.append({"node": nodes[pid], "cells": [pt(*cells[m]) for m in months]})
    rows.sort(key=lambda r: r["node"]["name"].lower())
    return {"months": months, "overall": [pt(*overall[m]) for m in months], "positions": rows,
            "opened": [opened[m] for m in months], "solved": [solved[m] for m in months]}


def drill_vs_spar(nodes, stats) -> dict:
    rows = []
    for nid, n in nodes.items():
        s = stats[nid]["own"]
        if s["drill_n"] == 0 and s["spar_n"] == 0:
            continue
        flags = []
        if s["drill_n"] >= 3 and s["spar_n"] == 0:
            flags.append("never used in sparring")
        if s["spar_rated"] >= 4 and s["spar_rate"] < 0.4:
            flags.append("fails in sparring")
        if s["drill_rated"] >= MIN_N and s["spar_rated"] >= MIN_N and s["drill_rate"] - s["spar_rate"] >= 0.3:
            flags.append("much better in drilling than sparring")
        rows.append({"node": n, "s": s, "flags": flags})
    rows.sort(key=lambda r: (not r["flags"], -(r["s"]["drill_n"] + r["s"]["spar_n"])))
    total_drill = sum(r["s"]["drill_n"] for r in rows)
    total_spar = sum(r["s"]["spar_n"] for r in rows)
    return {"rows": rows, "total_drill": total_drill, "total_spar": total_spar,
            "flagged": [r for r in rows if r["flags"]]}


def frequency(conn, today: date | None = None, n_weeks: int = 12) -> dict:
    today = today or date.today()
    start = week_start(today) - timedelta(weeks=n_weeks - 1)
    weeks = [start + timedelta(weeks=i) for i in range(n_weeks)]
    counts = {w: [0, 0] for w in weeks}
    sessions = conn.execute("SELECT date, gi, session_type, duration_min FROM session").fetchall()
    gi = defaultdict(int)
    types = defaultdict(int)
    total_min = 0
    for s in sessions:
        d = date.fromisoformat(s["date"])
        w = week_start(d)
        if w in counts:
            counts[w][0] += 1
            counts[w][1] += s["duration_min"] or 0
        gi[s["gi"]] += 1
        types[s["session_type"] or "—"] += 1
        total_min += s["duration_min"] or 0
    last4 = sum(counts[w][0] for w in weeks[-4:])
    first = min((s["date"] for s in sessions), default=None)
    return {
        "weeks": [{"start": w, "n": counts[w][0], "hours": round(counts[w][1] / 60, 1)} for w in weeks],
        "total": len(sessions), "hours": round(total_min / 60, 1), "gi": dict(gi),
        "types": sorted(types.items(), key=lambda t: -t[1]), "per_week_4": round(last4 / 4, 1), "first": first,
    }
