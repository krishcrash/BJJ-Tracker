"""Questions for coach, and their answers."""
from fastapi import APIRouter, Depends, Form, Request

from .. import repo
from ..db import get_db, now
from ..web import render
from .sessions import picker_data
from .sticking import _redirect, _safe

router = APIRouter()


@router.get("/coach")
def coach_page(request: Request, conn=Depends(get_db)):
    nodes = repo.load_nodes(conn, include_inactive=True)
    qs = [dict(r) for r in conn.execute(
        "SELECT * FROM coach_question ORDER BY (answer IS NULL OR answer='') DESC, asked_at DESC")]
    return render(request, "coach.html", qs=qs, nodes=nodes, picker=picker_data(conn))


@router.post("/coach")
def coach_add(node_id: str = Form(...), question: str = Form(...), back: str = Form(""), conn=Depends(get_db)):
    nid = repo.resolve_node(conn, node_id)
    if nid is None:
        raise repo.ValidationError("Choose the move or position the question is about.")
    question = question.strip()
    if not question:
        raise repo.ValidationError("Write a question.")
    with conn:
        conn.execute("INSERT INTO coach_question(node_id,question,asked_at) VALUES(?,?,?)", (nid, question, now()))
    return _redirect(_safe(back, "/coach"), "Question saved")


@router.post("/coach/{qid}/answer")
def coach_answer(qid: int, answer: str = Form(""), back: str = Form(""), conn=Depends(get_db)):
    answer = answer.strip()
    with conn:
        conn.execute("UPDATE coach_question SET answer=?, answered_at=? WHERE id=?",
                     (answer or None, now() if answer else None, qid))
    return _redirect(_safe(back, "/coach"), "Answer saved" if answer else "Answer cleared")


@router.post("/coach/{qid}/delete")
def coach_delete(qid: int, conn=Depends(get_db)):
    with conn:
        conn.execute("DELETE FROM coach_question WHERE id=?", (qid,))
    return _redirect("/coach", "Question deleted")
