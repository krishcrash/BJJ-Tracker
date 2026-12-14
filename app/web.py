"""Template rendering helpers."""
from datetime import date, datetime
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import repo

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def nice_date(value) -> str:
    if not value:
        return ""
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    today = date.today()
    if d == today:
        return "Today"
    if (today - d).days == 1:
        return "Yesterday"
    if d.year == today.year:
        return d.strftime("%a %-d %b")
    return d.strftime("%-d %b %Y")


def nice_dt(value) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return nice_date(dt.date().isoformat()) + dt.strftime(" %H:%M")


def pct(value) -> str:
    return "–" if value is None else f"{round(value * 100)}%"


templates.env.filters["nice_date"] = nice_date
templates.env.filters["nice_dt"] = nice_dt
templates.env.filters["pct"] = pct
templates.env.globals["KIND_LABELS"] = repo.KIND_LABELS
templates.env.globals["item_kind"] = repo.item_kind


def render(request: Request, name: str, status_code: int = 200, **ctx):
    ctx.setdefault("msg", request.query_params.get("msg"))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def nl2br(text: str) -> Markup:
    from markupsafe import escape
    return Markup("<br>".join(escape(text or "").split("\n")))


templates.env.filters["nl2br"] = nl2br
templates.env.filters["parent_path"] = lambda path: " › ".join(str(path).split(" > ")[:-1])
