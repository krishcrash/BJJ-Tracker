"""Moves library: node pages, add/edit/rename/merge/archive, "leads to" links, untagged items."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from .. import analysis, repo
from ..db import KINDS, get_db, now
from ..web import render
from .sessions import picker_data

router = APIRouter()


def _back(url, msg):
    from urllib.parse import quote_plus
    return RedirectResponse(f"{url}{'&' if '?' in url else '?'}msg={quote_plus(msg)}", status_code=303)


@router.get("/moves")
def moves_admin(request: Request, conn=Depends(get_db)):
    all_nodes = repo.load_nodes(conn, include_inactive=True)
    archived = [n for n in all_nodes.values() if n["archived"] and n["merged_into_id"] is None]
    merged = [n for n in all_nodes.values() if n["merged_into_id"] is not None]
    positions = [n for n in all_nodes.values() if n["active"] and n["kind"] != "move"]
    positions.sort(key=lambda n: n["path"].lower())
    n_untagged = conn.execute("SELECT COUNT(*) FROM item WHERE node_id IS NULL").fetchone()[0]
    return render(request, "moves.html", archived=archived, merged=merged, all_nodes=all_nodes,
                  positions=positions, n_untagged=n_untagged, parent=request.query_params.get("parent"))


@router.post("/nodes")
def node_create(kind: str = Form(...), name: str = Form(...), parent_id: str = Form(""),
                description: str = Form(""), gi_mode: str = Form("both"), conn=Depends(get_db)):
    with conn:
        nid = repo.create_node(conn, kind, name, parent_id or None, description, gi_mode)
    return _back(f"/nodes/{nid}", "Added")


@router.get("/nodes/{nid}")
def node_page(nid: int, request: Request, conn=Depends(get_db)):
    all_nodes = repo.load_nodes(conn, include_inactive=True)
    node = all_nodes.get(nid)
    if node is None:
        return render(request, "error.html", status_code=404, error="Move not found.", back="/tree")
    if node["merged_into_id"]:
        return _back(f"/nodes/{repo.resolve_node(conn, nid)}", f'"{node["name"]}" was merged into this')
    nodes = repo.load_nodes(conn)
    stats = analysis.node_stats(conn, nodes).get(nid) if node["active"] else None
    sub_ids = [nid] + repo.descendants(nodes, nid) if node["active"] else [nid]
    q = ",".join("?" * len(sub_ids))
    sps = [dict(r) for r in conn.execute(
        f"SELECT * FROM sticking_point WHERE node_id IN ({q}) ORDER BY status='solved', updated_at DESC", sub_ids)]
    anc = repo.ancestors(all_nodes, nid)
    anc_sps = [dict(r) for r in conn.execute(
        f"SELECT * FROM sticking_point WHERE status<>'solved' AND node_id IN ({','.join('?' * len(anc))})", anc)] if anc else []
    questions = [dict(r) for r in conn.execute(
        f"SELECT * FROM coach_question WHERE node_id IN ({q}) ORDER BY (answer IS NULL OR answer='') DESC, asked_at DESC",
        sub_ids)]
    anc_qs = [dict(r) for r in conn.execute(
        f"SELECT * FROM coach_question WHERE node_id IN ({','.join('?' * len(anc))}) ORDER BY asked_at DESC", anc)] if anc else []
    links_out = [dict(r) for r in conn.execute("SELECT * FROM link WHERE from_node=?", (nid,))]
    links_in = [dict(r) for r in conn.execute("SELECT * FROM link WHERE to_node=?", (nid,))]
    items = [dict(r) for r in conn.execute(
        f"""SELECT i.*, s.date FROM item i JOIN session s ON s.id=i.session_id
            WHERE i.node_id IN ({q}) ORDER BY s.date DESC, i.id DESC LIMIT 30""", sub_ids)]
    return render(request, "node.html", node=node, nodes=all_nodes, stats=stats, sps=sps, anc_sps=anc_sps,
                  questions=questions, anc_qs=anc_qs, links_out=links_out, links_in=links_in, items=items,
                  ancestors=list(reversed(anc)), picker=picker_data(conn), min_n=analysis.MIN_N,
                  children=[all_nodes[c] for c in node["children"]])


@router.post("/nodes/{nid}/edit")
def node_edit(nid: int, name: str = Form(...), description: str = Form(""), gi_mode: str = Form("both"),
              kind: str = Form(...), parent_id: str = Form(""), conn=Depends(get_db)):
    nodes = repo.load_nodes(conn)
    if nid not in nodes:
        raise repo.ValidationError("Move not found.")
    name = name.strip()
    if not name:
        raise repo.ValidationError("A name is required.")
    if kind not in KINDS:
        raise repo.ValidationError("Unknown kind.")
    if gi_mode not in ("both", "gi", "nogi"):
        gi_mode = "both"
    pid = repo.resolve_node(conn, parent_id) if parent_id else None
    if kind == "position":
        pid = None
    elif pid is None:
        raise repo.ValidationError("Sub-positions and moves need a parent.")
    if pid is not None and (pid == nid or pid in repo.descendants(nodes, nid)):
        raise repo.ValidationError("Can't put a move under itself.")
    with conn:
        conn.execute("UPDATE node SET name=?, description=?, gi_mode=?, kind=?, parent_id=?, updated_at=? WHERE id=?",
                     (name, description.strip(), gi_mode, kind, pid, now(), nid))
    return _back(f"/nodes/{nid}", "Saved")


@router.post("/nodes/{nid}/merge")
def node_merge(nid: int, target_id: int = Form(...), conn=Depends(get_db)):
    target = repo.resolve_node(conn, target_id)
    repo.merge_nodes(conn, nid, target)
    return _back(f"/nodes/{target}", "Merged. All history now points here")


@router.post("/nodes/{nid}/archive")
def node_archive(nid: int, conn=Depends(get_db)):
    with conn:
        conn.execute("UPDATE node SET archived=1, updated_at=? WHERE id=?", (now(), nid))
    return _back("/moves", "Archived. History is kept, and you can restore it below")


@router.post("/nodes/{nid}/unarchive")
def node_unarchive(nid: int, conn=Depends(get_db)):
    with conn:
        conn.execute("UPDATE node SET archived=0, updated_at=? WHERE id=?", (now(), nid))
    return _back(f"/nodes/{nid}", "Restored")


@router.post("/nodes/{nid}/links")
def link_add(nid: int, other_id: int = Form(...), direction: str = Form("out"), note: str = Form(""),
             conn=Depends(get_db)):
    other = repo.resolve_node(conn, other_id)
    if other is None or other == nid:
        raise repo.ValidationError("Pick a different move.")
    frm, to = (nid, other) if direction == "out" else (other, nid)
    with conn:
        conn.execute("INSERT OR IGNORE INTO link(from_node,to_node,note,created_at) VALUES(?,?,?,?)",
                     (frm, to, note.strip(), now()))
    return _back(f"/nodes/{nid}", "Link added")


@router.post("/links/{lid}/delete")
def link_delete(lid: int, back: str = Form("/tree"), conn=Depends(get_db)):
    with conn:
        conn.execute("DELETE FROM link WHERE id=?", (lid,))
    return _back(back if back.startswith("/") else "/tree", "Link removed")


@router.get("/untagged")
def untagged(request: Request, conn=Depends(get_db)):
    rows = [dict(r) for r in conn.execute(
        """SELECT i.*, s.date FROM item i JOIN session s ON s.id=i.session_id
           WHERE i.node_id IS NULL ORDER BY s.date DESC, i.id""")]
    return render(request, "untagged.html", items=rows, picker=picker_data(conn))


@router.post("/api/items/{iid}/node")
async def item_set_node(iid: int, request: Request, conn=Depends(get_db)):
    data = await request.json()
    nid = repo.resolve_node(conn, data.get("node_id"))
    if nid is None:
        raise repo.ValidationError("Move not found.")
    with conn:
        conn.execute("UPDATE item SET node_id=? WHERE id=?", (nid, iid))
        # a sticking point that came only from this item, and has no move yet, follows it
        conn.execute(
            """UPDATE sticking_point SET node_id=? WHERE node_id IS NULL AND id IN
               (SELECT sticking_point_id FROM sp_occurrence WHERE item_id=?)""", (nid, iid))
    return {"ok": True}


@router.post("/nodes/{nid}/star")
def node_star(nid: int, conn=Depends(get_db)):
    """Toggle 'part of my game'. Only the flag changes: no history or rating is touched."""
    with conn:
        conn.execute("UPDATE node SET starred = 1 - starred WHERE id=?", (nid,))
    return RedirectResponse(f"/nodes/{nid}", status_code=303)


@router.post("/links/{lid}/star")
def link_star(lid: int, back: str = Form("/tree?view=mine"), conn=Depends(get_db)):
    with conn:
        conn.execute("UPDATE link SET starred = 1 - starred WHERE id=?", (lid,))
    return RedirectResponse(back if back.startswith("/") else "/tree", status_code=303)
