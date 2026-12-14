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


def short_date(value) -> str:
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        return ""
    return d.strftime("%-d %b") if d.year == date.today().year else d.strftime("%b %Y")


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
templates.env.filters["short_date"] = short_date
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


# Simple line icons (24x24, stroke = currentColor) used instead of emoji.
ICONS = {
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5.5 9.5V20h13V9.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "moves": '<circle cx="5" cy="12" r="2.3"/><circle cx="19" cy="5.5" r="2.3"/><circle cx="19" cy="18.5" r="2.3"/><path d="M7.2 11 16.8 6.6M7.2 13l9.6 4.4"/>',
    "chart": '<path d="M4 20V11M10 20V5M16 20v-6M21 20H3"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "chevron": '<path d="m9 6 6 6-6 6"/>',
    "back": '<path d="m15 6-6 6 6 6"/>',
    "star": '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
    "alert": '<path d="M12 9v4M12 16.5h.01"/><path d="M10.3 4.2 2.6 17.6A2 2 0 0 0 4.3 20.6h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0z"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r=".8"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "x": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
    "help": '<circle cx="12" cy="12" r="8.5"/><path d="M9.7 9.4a2.4 2.4 0 1 1 3.3 2.2c-.6.3-1 .8-1 1.5v.4M12 16.6h.01"/>',
    "pulse": '<path d="M3 12h4l2.2-5 4.2 10 2.2-5H21"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    "diagram": '<rect x="3" y="4" width="6" height="5" rx="1.2"/><rect x="15" y="4" width="6" height="5" rx="1.2"/><rect x="15" y="15" width="6" height="5" rx="1.2"/><path d="M9 6.5h6M12 6.5v11h3"/>',
    "table": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M3.5 14.5h17M9.5 4.5v15"/>',
    "minus": '<path d="M5 12h14"/>',
    "fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/>',
    "download": '<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
}


def icon(name: str, cls: str = "", size: int = 20) -> Markup:
    return Markup(f'<svg class="ic {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
                  f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
                  f'aria-hidden="true">{ICONS[name]}</svg>')


templates.env.globals["icon"] = icon
