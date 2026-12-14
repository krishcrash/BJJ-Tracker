"""Import sessions from a CSV: upload -> match columns -> preview -> import (with undo)."""
import re
import secrets
import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import importer
from ..db import data_dir, get_db, get_setting, set_setting, now
from ..web import render
from .sessions import _session_types, picker_data

router = APIRouter()
TOKEN = re.compile(r"^[0-9a-f]{16}$")


def _dir():
    d = data_dir() / "imports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _prune():
    cutoff = time.time() - 24 * 3600
    for f in _dir().glob("*.csv"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)


def _load(token: str):
    if not TOKEN.match(token):
        return None
    f = _dir() / f"{token}.csv"
    return f.read_text(encoding="utf-8") if f.exists() else None


def _last_import(conn):
    last = get_setting(conn, "last_import")
    return last if isinstance(last, dict) else None


@router.get("/import")
def import_start(request: Request, conn=Depends(get_db)):
    return render(request, "import.html", last=_last_import(conn), error=None)


@router.post("/import")
async def import_upload(request: Request, conn=Depends(get_db)):
    form = await request.form()
    upload = form.get("file")
    raw = b""
    if upload is not None and hasattr(upload, "read"):
        raw = await upload.read(importer.MAX_BYTES + 1)
    if not raw.strip():
        raw = (form.get("pasted") or "").encode("utf-8")
    error = None
    if not raw.strip():
        error = "Choose a CSV file, or paste the contents."
    elif len(raw) > importer.MAX_BYTES:
        error = "That file is over 5 MB. Split it into smaller files."
    else:
        text = importer.decode(raw)
        try:
            importer.parse_csv(text)
        except importer.ImportError_ as e:
            error = str(e)
    if error:
        return render(request, "import.html", status_code=400, last=_last_import(conn), error=error)
    _prune()
    token = secrets.token_hex(8)
    (_dir() / f"{token}.csv").write_text(text, encoding="utf-8")
    return RedirectResponse(f"/import/{token}", status_code=303)


def _opts_from(form) -> dict:
    return {
        "dayfirst": form.get("dayfirst", "1") == "1",
        "default_gi": form.get("default_gi") if form.get("default_gi") in ("gi", "nogi") else "gi",
        "default_type": (form.get("default_type") or "Class")[:100],
        "default_part": "spar" if form.get("default_part") == "spar" else "drill",
        "commas": {"1": True, "0": False}.get(form.get("commas"), "auto"),
        "skip_existing": form.get("skip_existing", "1") == "1",
        "sp_mode": form.get("sp_mode") if form.get("sp_mode") in importer.SP_MODES else "recent",
    }


def _links_from(form) -> dict[str, int]:
    out = {}
    for t, i in zip(form.getlist("ltext"), form.getlist("lid")):
        if t and i and str(i).isdigit():
            out[importer.norm(t)] = int(i)
    return out


@router.get("/import/{token}")
def import_map(request: Request, token: str, conn=Depends(get_db)):
    text = _load(token)
    if text is None:
        return RedirectResponse("/import?msg=" + quote("That upload has expired. Please upload it again."), 303)
    header, body = importer.parse_csv(text)
    mapping = importer.guess_mapping(header, body)
    samples = [[r[i] for r in body if r[i]][:3] for i in range(len(header))]
    types = _session_types(conn)
    return render(request, "import_map.html", token=token, header=header, samples=samples, mapping=mapping,
                  fields=importer.FIELDS, n_rows=len(body), opts=_opts_from({"default_type": types[0]}),
                  types=types, sp_modes=importer.SP_MODES)


@router.post("/import/{token}/preview")
async def import_preview(request: Request, token: str, conn=Depends(get_db)):
    text = _load(token)
    if text is None:
        return RedirectResponse("/import?msg=" + quote("That upload has expired. Please upload it again."), 303)
    form = await request.form()
    header, body = importer.parse_csv(text)
    mapping = [form.get(f"col_{i}", "") for i in range(len(header))]
    opts = {**_opts_from(form), "types": _session_types(conn)}
    links = _links_from(form)
    linked = [(t, int(i)) for t, i in zip(form.getlist("ltext"), form.getlist("lid")) if t and str(i).isdigit()]
    ctx = dict(token=token, header=header, mapping=mapping, opts=opts, linked=linked,
               fields=dict(importer.FIELDS), sp_modes=importer.SP_MODES)
    try:
        built = importer.build(conn, header, body, mapping, opts, links)
    except importer.ImportError_ as e:
        samples = [[r[i] for r in body if r[i]][:3] for i in range(len(header))]
        return render(request, "import_map.html", status_code=400, error=str(e), samples=samples,
                      fields=importer.FIELDS, n_rows=len(body), types=_session_types(conn), token=token,
                      header=header, mapping=mapping, opts=opts, sp_modes=importer.SP_MODES)
    nodes = picker_data(conn)
    names = {n["id"]: n["path"] for n in nodes["nodes"]}
    return render(request, "import_preview.html", built=built, picker=nodes, names=names,
                  types=_session_types(conn), **ctx)


@router.post("/import/{token}/run")
async def import_run(request: Request, token: str, conn=Depends(get_db)):
    text = _load(token)
    if text is None:
        return RedirectResponse("/import?msg=" + quote("That upload has expired. Please upload it again."), 303)
    form = await request.form()
    header, body = importer.parse_csv(text)
    mapping = [form.get(f"col_{i}", "") for i in range(len(header))]
    opts = {**_opts_from(form), "types": _session_types(conn)}
    built = importer.build(conn, header, body, mapping, opts, _links_from(form))
    if not built["sessions"]:
        return RedirectResponse("/import?msg=" + quote("Nothing to import."), 303)
    res = importer.run(conn, built, opts["sp_mode"])
    with conn:
        set_setting(conn, "last_import", {
            "at": now(), "sessions": res["session_ids"], "sps": res["sp_ids"],
            "first": built["first_date"], "last": built["last_date"]})
    (_dir() / f"{token}.csv").unlink(missing_ok=True)
    n = len(res["session_ids"])
    msg = f"Imported {n} session{'s' if n != 1 else ''}. You can undo this from More › Import."
    return RedirectResponse("/sessions?msg=" + quote(msg), 303)


@router.post("/import/undo")
def import_undo(request: Request, conn=Depends(get_db)):
    last = _last_import(conn)
    if not last:
        return RedirectResponse("/import", 303)
    n = importer.undo(conn, last.get("sessions", []), last.get("sps", []))
    with conn:
        set_setting(conn, "last_import", None)
    return RedirectResponse("/import?msg=" + quote(f"Removed {n} imported session{'s' if n != 1 else ''}."), 303)
