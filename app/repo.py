"""Data access and write logic shared by routes, analysis and export."""
from __future__ import annotations

import sqlite3
from datetime import date as date_cls

from .db import now

PARTS = ("drill", "spar")
OUTCOMES = ("good", "bad")
SIDES = ("top", "bottom")
GOALS = ("sweep", "pass", "escape", "submit", "takedown", "retain")
GI = ("gi", "nogi")
SP_STATUSES = ("struggling", "improving", "solved")
OPEN_SP = ("struggling", "improving")
FOCUS_RESULTS = ("not_tried", "tried", "worked")
MAX_FOCUS = 2


class ValidationError(ValueError):
    pass


# ---------------------------------------------------------------- nodes

def load_nodes(conn, include_inactive: bool = False) -> dict[int, dict]:
    """All nodes keyed by id, each with 'path', 'depth' and 'children' (active ids only)."""
    rows = conn.execute("SELECT * FROM node ORDER BY name COLLATE NOCASE").fetchall()
    nodes = {r["id"]: dict(r) for r in rows}
    for n in nodes.values():
        n["active"] = not n["archived"] and n["merged_into_id"] is None
        n["children"] = []
    for n in nodes.values():
        if n["parent_id"] in nodes and n["active"]:
            nodes[n["parent_id"]]["children"].append(n["id"])
    for n in nodes.values():
        parts, cur, seen = [], n, set()
        while cur is not None and cur["id"] not in seen:
            seen.add(cur["id"])
            parts.append(cur["name"])
            cur = nodes.get(cur["parent_id"])
        n["path"] = " > ".join(reversed(parts))
        n["depth"] = len(parts) - 1
    if not include_inactive:
        return {k: v for k, v in nodes.items() if v["active"]}
    return nodes


def roots(nodes: dict) -> list[int]:
    return [n["id"] for n in nodes.values() if n["parent_id"] is None or n["parent_id"] not in nodes]


def ancestors(nodes: dict, node_id: int) -> list[int]:
    """Parent, grandparent, ... (nearest first)."""
    out, cur = [], nodes.get(node_id)
    while cur and cur["parent_id"] in nodes and cur["parent_id"] not in out:
        out.append(cur["parent_id"])
        cur = nodes[cur["parent_id"]]
    return out


def descendants(nodes: dict, node_id: int) -> list[int]:
    out, stack = [], list(nodes.get(node_id, {}).get("children", []))
    while stack:
        nid = stack.pop()
        out.append(nid)
        stack.extend(nodes[nid]["children"])
    return out


def resolve_node(conn, node_id) -> int | None:
    """Follow merges; None if missing."""
    if node_id in (None, "", 0):
        return None
    seen = set()
    nid = int(node_id)
    while nid not in seen:
        seen.add(nid)
        row = conn.execute("SELECT id, merged_into_id FROM node WHERE id=?", (nid,)).fetchone()
        if row is None:
            return None
        if row["merged_into_id"] is None:
            return row["id"]
        nid = row["merged_into_id"]
    return None


def recent_node_ids(conn, limit: int = 12) -> list[int]:
    rows = conn.execute(
        """SELECT i.node_id, MAX(s.date || printf('%010d', i.id)) AS last
           FROM item i JOIN session s ON s.id = i.session_id
           JOIN node n ON n.id = i.node_id
           WHERE n.archived = 0 AND n.merged_into_id IS NULL
           GROUP BY i.node_id ORDER BY last DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [r["node_id"] for r in rows]


def create_node(conn, kind, name, parent_id=None, description="", gi_mode="both") -> int:
    name = (name or "").strip()
    if not name:
        raise ValidationError("A name is required.")
    if kind not in ("position", "subposition", "move"):
        raise ValidationError("Unknown kind.")
    if gi_mode not in ("both", "gi", "nogi"):
        gi_mode = "both"
    parent_id = resolve_node(conn, parent_id)
    if kind == "position":
        parent_id = None
    elif parent_id is None:
        raise ValidationError("Sub-positions and moves need a parent.")
    ts = now()
    cur = conn.execute(
        "INSERT INTO node(kind,parent_id,name,description,gi_mode,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        (kind, parent_id, name, (description or "").strip(), gi_mode, ts, ts),
    )
    return cur.lastrowid


def merge_nodes(conn, src: int, dst: int) -> None:
    """Merge src into dst. All history is re-pointed; src is kept, marked merged."""
    if src == dst:
        raise ValidationError("Can't merge a move into itself.")
    nodes = load_nodes(conn)
    if src not in nodes or dst not in nodes:
        raise ValidationError("Both moves must exist and be active.")
    if dst in descendants(nodes, src):
        raise ValidationError("Can't merge into one of its own children.")
    ts = now()
    with conn:
        conn.execute("UPDATE item SET node_id=? WHERE node_id=?", (dst, src))
        conn.execute("UPDATE sticking_point SET node_id=? WHERE node_id=?", (dst, src))
        conn.execute("UPDATE coach_question SET node_id=? WHERE node_id=?", (dst, src))
        conn.execute("UPDATE node SET parent_id=?, updated_at=? WHERE parent_id=? AND id<>?", (dst, ts, src, dst))
        for link in conn.execute("SELECT * FROM link WHERE from_node=? OR to_node=?", (src, src)).fetchall():
            frm = dst if link["from_node"] == src else link["from_node"]
            to = dst if link["to_node"] == src else link["to_node"]
            exists = conn.execute("SELECT id FROM link WHERE from_node=? AND to_node=?", (frm, to)).fetchone()
            if frm == to or exists:
                if exists and link["starred"]:
                    conn.execute("UPDATE link SET starred=1 WHERE id=?", (exists["id"],))
                conn.execute("DELETE FROM link WHERE id=?", (link["id"],))
            else:
                conn.execute("UPDATE link SET from_node=?, to_node=? WHERE id=?", (frm, to, link["id"]))
        src_row = conn.execute("SELECT starred FROM node WHERE id=?", (src,)).fetchone()
        if src_row["starred"]:
            conn.execute("UPDATE node SET starred=1 WHERE id=?", (dst,))
        conn.execute("UPDATE node SET merged_into_id=?, starred=0, updated_at=? WHERE id=?", (dst, ts, src))


# ---------------------------------------------------------------- sessions

def _clean_str(v, maxlen=5000) -> str:
    return (str(v) if v is not None else "").strip()[:maxlen]


def _validate_session(data: dict) -> dict:
    try:
        d = date_cls.fromisoformat(str(data.get("date", "")))
    except ValueError:
        raise ValidationError("Please give a valid date.")
    gi = data.get("gi")
    if gi not in GI:
        raise ValidationError("Choose gi or no-gi.")
    dur = data.get("duration_min")
    if dur in (None, ""):
        dur = None
    else:
        try:
            dur = int(dur)
        except (TypeError, ValueError):
            raise ValidationError("Length must be a number of minutes.")
        if dur < 0 or dur > 24 * 60:
            raise ValidationError("Length looks wrong.")
    return {
        "date": d.isoformat(),
        "gi": gi,
        "session_type": _clean_str(data.get("session_type"), 100),
        "duration_min": dur,
        "notes": _clean_str(data.get("notes"), 20000),
        "injury_note": _clean_str(data.get("injury_note"), 5000),
    }


def _validate_item(conn, raw: dict) -> dict | None:
    part = raw.get("part")
    if part not in PARTS:
        raise ValidationError("Each item must be drilled or sparring.")
    outcome = raw.get("outcome") or None
    if outcome not in (None, *OUTCOMES):
        raise ValidationError("Bad outcome.")
    sub = 1 if (raw.get("sub") and part == "spar") else 0
    if sub and outcome is None:
        raise ValidationError("A submission must be landed or conceded.")
    side = raw.get("side") or None
    goal = raw.get("goal") or None
    if side not in (None, *SIDES):
        raise ValidationError("Bad top/bottom tag.")
    if goal not in (None, *GOALS):
        raise ValidationError("Bad goal tag.")
    node_id = resolve_node(conn, raw.get("node_id"))
    item = {
        "part": part, "sub": sub, "outcome": outcome, "node_id": node_id,
        "description": _clean_str(raw.get("description")),
        "struggle": _clean_str(raw.get("struggle")),
        "note": _clean_str(raw.get("note")),
        "side": side, "goal": goal,
        "opened_up": _clean_str(raw.get("opened_up")),
        "copied_from_item_id": raw.get("copied_from_item_id") or None,
    }
    if item["node_id"] is None and not item["description"] and not item["struggle"]:
        return None  # an empty row: ignore it
    return item


def item_needs_sp(item) -> bool:
    return item["outcome"] == "bad" or bool(item["struggle"])


def sp_title_for(conn, item) -> str:
    if item["struggle"]:
        return item["struggle"][:200]
    if item["description"]:
        return item["description"][:200]
    if item["node_id"]:
        name = conn.execute("SELECT name FROM node WHERE id=?", (item["node_id"],)).fetchone()["name"]
        if item["part"] == "spar" and item["sub"]:
            return f"Conceded: {name}"
        return name
    return "Untitled sticking point"


def create_sp(conn, title, node_id, note="") -> int:
    ts = now()
    cur = conn.execute(
        "INSERT INTO sticking_point(title,node_id,status,created_at,updated_at) VALUES(?,?, 'struggling', ?, ?)",
        (title, node_id, ts, ts),
    )
    conn.execute(
        "INSERT INTO sp_status_log(sticking_point_id,status,note,changed_at) VALUES(?, 'struggling', ?, ?)",
        (cur.lastrowid, note, ts),
    )
    return cur.lastrowid


def save_session(conn, data: dict, session_id: int | None = None) -> tuple[int, list[int]]:
    """Create or update a session and its items. Returns (session_id, new sticking point ids)."""
    s = _validate_session(data)
    raw_items = data.get("items") or []
    if not isinstance(raw_items, list):
        raise ValidationError("Bad items.")
    ts = now()
    new_sps: list[int] = []
    with conn:
        if session_id is None:
            cur = conn.execute(
                "INSERT INTO session(date,gi,session_type,duration_min,notes,injury_note,created_at,updated_at)"
                " VALUES(:date,:gi,:session_type,:duration_min,:notes,:injury_note,:ts,:ts)",
                {**s, "ts": ts},
            )
            session_id = cur.lastrowid
        else:
            if not conn.execute("SELECT 1 FROM session WHERE id=?", (session_id,)).fetchone():
                raise ValidationError("Session not found.")
            conn.execute(
                "UPDATE session SET date=:date, gi=:gi, session_type=:session_type, duration_min=:duration_min,"
                " notes=:notes, injury_note=:injury_note, updated_at=:ts WHERE id=:id",
                {**s, "ts": ts, "id": session_id},
            )
        existing = {r["id"] for r in conn.execute("SELECT id FROM item WHERE session_id=?", (session_id,))}
        kept: set[int] = set()
        sort = 0
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise ValidationError("Bad item.")
            item = _validate_item(conn, raw)
            if item is None:
                continue
            sort += 1
            item["sort"] = sort
            item_id = raw.get("id")
            if item_id in existing:
                conn.execute(
                    "UPDATE item SET part=:part, sub=:sub, outcome=:outcome, node_id=:node_id,"
                    " description=:description, struggle=:struggle, note=:note, side=:side, goal=:goal,"
                    " opened_up=:opened_up, sort=:sort WHERE id=:id",
                    {**item, "id": item_id},
                )
            else:
                if item["copied_from_item_id"] and not conn.execute(
                        "SELECT 1 FROM item WHERE id=?", (item["copied_from_item_id"],)).fetchone():
                    item["copied_from_item_id"] = None
                cur = conn.execute(
                    "INSERT INTO item(session_id,part,sub,outcome,node_id,description,struggle,note,side,goal,"
                    "opened_up,copied_from_item_id,sort) VALUES(:sid,:part,:sub,:outcome,:node_id,:description,"
                    ":struggle,:note,:side,:goal,:opened_up,:copied_from_item_id,:sort)",
                    {**item, "sid": session_id},
                )
                item_id = cur.lastrowid
            kept.add(item_id)

            # sticking points: anything struggled with
            if item_needs_sp(item):
                has = conn.execute("SELECT 1 FROM sp_occurrence WHERE item_id=?", (item_id,)).fetchone()
                if not has:
                    sp_id = raw.get("sp_id")
                    valid = sp_id and conn.execute(
                        "SELECT 1 FROM sticking_point WHERE id=?", (sp_id,)).fetchone()
                    if not valid:
                        sp_id = create_sp(conn, sp_title_for(conn, item), item["node_id"],
                                          note=f"From session on {s['date']}")
                        new_sps.append(sp_id)
                    conn.execute("INSERT INTO sp_occurrence VALUES(?,?)", (sp_id, item_id))
                    conn.execute("UPDATE sticking_point SET updated_at=? WHERE id=?", (ts, sp_id))

        removed = existing - kept
        if removed:
            q = ",".join("?" * len(removed))
            touched = [r[0] for r in conn.execute(
                f"SELECT DISTINCT sticking_point_id FROM sp_occurrence WHERE item_id IN ({q})", tuple(removed))]
            conn.execute(f"DELETE FROM item WHERE id IN ({q})", tuple(removed))
            _drop_orphan_sps(conn, touched)
    return session_id, new_sps


def _drop_orphan_sps(conn, sp_ids):
    """Remove sticking points that only existed because of now-deleted items."""
    for sp_id in sp_ids:
        occ = conn.execute("SELECT COUNT(*) FROM sp_occurrence WHERE sticking_point_id=?", (sp_id,)).fetchone()[0]
        logs = conn.execute("SELECT COUNT(*) FROM sp_status_log WHERE sticking_point_id=?", (sp_id,)).fetchone()[0]
        foc = conn.execute("SELECT COUNT(*) FROM focus WHERE sticking_point_id=?", (sp_id,)).fetchone()[0]
        if occ == 0 and logs <= 1 and foc == 0:
            conn.execute("DELETE FROM sticking_point WHERE id=?", (sp_id,))


def delete_session(conn, session_id: int) -> None:
    with conn:
        touched = [r[0] for r in conn.execute(
            "SELECT DISTINCT o.sticking_point_id FROM sp_occurrence o JOIN item i ON i.id=o.item_id"
            " WHERE i.session_id=?", (session_id,))]
        conn.execute("DELETE FROM session WHERE id=?", (session_id,))
        _drop_orphan_sps(conn, touched)


def session_items(conn, session_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM item WHERE session_id=? ORDER BY sort, id", (session_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        sp = conn.execute("SELECT sticking_point_id FROM sp_occurrence WHERE item_id=? LIMIT 1", (r["id"],)).fetchone()
        d["sp_id"] = sp[0] if sp else None
        out.append(d)
    return out


def item_kind(item) -> str:
    if item["part"] == "drill":
        return "drill"
    if item["sub"]:
        return "sub_landed" if item["outcome"] == "good" else "sub_conceded"
    return {"good": "went_well", "bad": "went_poorly"}.get(item["outcome"], "spar_unrated")


KIND_LABELS = {
    "drill": "Drilled", "went_well": "Went well", "went_poorly": "Went poorly",
    "sub_landed": "Sub landed", "sub_conceded": "Sub conceded", "spar_unrated": "Sparring (unrated)",
}


# ---------------------------------------------------------------- sticking points

def set_sp_status(conn, sp_id: int, status: str, note: str = "") -> None:
    if status not in SP_STATUSES:
        raise ValidationError("Unknown status.")
    ts = now()
    with conn:
        conn.execute("UPDATE sticking_point SET status=?, updated_at=? WHERE id=?", (status, ts, sp_id))
        conn.execute(
            "INSERT INTO sp_status_log(sticking_point_id,status,note,changed_at) VALUES(?,?,?,?)",
            (sp_id, status, _clean_str(note), ts),
        )
        if status == "solved":
            conn.execute("UPDATE focus SET ended_at=? WHERE sticking_point_id=? AND ended_at IS NULL", (ts, sp_id))


def merge_sps(conn, src: int, dst: int) -> None:
    """Fold sticking point src into dst (occurrences, history, focus). src is deleted."""
    if src == dst:
        raise ValidationError("Can't merge a sticking point into itself.")
    for sid in (src, dst):
        if not conn.execute("SELECT 1 FROM sticking_point WHERE id=?", (sid,)).fetchone():
            raise ValidationError("Sticking point not found.")
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO sp_occurrence SELECT ?, item_id FROM sp_occurrence WHERE sticking_point_id=?",
            (dst, src))
        src_title = conn.execute("SELECT title FROM sticking_point WHERE id=?", (src,)).fetchone()["title"]
        conn.execute("UPDATE sp_status_log SET sticking_point_id=? WHERE sticking_point_id=?", (dst, src))
        conn.execute(
            "INSERT INTO sp_status_log(sticking_point_id,status,note,changed_at)"
            " SELECT id, status, ?, ? FROM sticking_point WHERE id=?",
            (f'Merged in "{src_title}"', now(), dst))
        conn.execute("UPDATE focus SET sticking_point_id=? WHERE sticking_point_id=?", (dst, src))
        conn.execute("DELETE FROM sticking_point WHERE id=?", (src,))
        conn.execute("UPDATE sticking_point SET updated_at=? WHERE id=?", (now(), dst))


def open_sps_by_node(conn) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in conn.execute(
            "SELECT id, title, node_id, status FROM sticking_point WHERE status IN ('struggling','improving')"
            " AND node_id IS NOT NULL ORDER BY updated_at DESC"):
        out.setdefault(r["node_id"], []).append(dict(r))
    return out


def open_sps(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM sticking_point WHERE status IN ('struggling','improving') ORDER BY updated_at DESC")]


# ---------------------------------------------------------------- focus

def active_focus(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT f.*, sp.title, sp.status, sp.node_id FROM focus f
           JOIN sticking_point sp ON sp.id = f.sticking_point_id
           WHERE f.ended_at IS NULL ORDER BY f.started_at""").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        counts = {k: 0 for k in FOCUS_RESULTS}
        for c in conn.execute("SELECT result, COUNT(*) n FROM focus_check WHERE focus_id=? GROUP BY result", (r["id"],)):
            counts[c["result"]] = c["n"]
        d["counts"] = counts
        d["checks"] = sum(counts.values())
        out.append(d)
    return out


def start_focus(conn, sp_id: int) -> None:
    sp = conn.execute("SELECT status FROM sticking_point WHERE id=?", (sp_id,)).fetchone()
    if not sp:
        raise ValidationError("Sticking point not found.")
    if conn.execute("SELECT 1 FROM focus WHERE sticking_point_id=? AND ended_at IS NULL", (sp_id,)).fetchone():
        return
    n = conn.execute("SELECT COUNT(*) FROM focus WHERE ended_at IS NULL").fetchone()[0]
    if n >= MAX_FOCUS:
        raise ValidationError(f"You already have {MAX_FOCUS} focus points. End one first.")
    with conn:
        conn.execute("INSERT INTO focus(sticking_point_id, started_at) VALUES(?,?)", (sp_id, now()))


def end_focus(conn, focus_id: int) -> None:
    with conn:
        conn.execute("UPDATE focus SET ended_at=? WHERE id=? AND ended_at IS NULL", (now(), focus_id))


def record_focus_check(conn, session_id: int, focus_id: int, result: str) -> None:
    if result not in FOCUS_RESULTS:
        raise ValidationError("Unknown result.")
    with conn:
        conn.execute(
            "INSERT INTO focus_check(session_id,focus_id,result) VALUES(?,?,?)"
            " ON CONFLICT(session_id,focus_id) DO UPDATE SET result=excluded.result",
            (session_id, focus_id, result))
