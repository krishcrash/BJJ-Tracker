"""Import sessions from a spreadsheet saved as CSV.

Two layouts are understood, and can be mixed in one file:
- one row per session, with columns that each list moves ("Drilled", "Went well", ...);
- one row per technique, with a technique column plus drilled/sparred and a result.

Rows with an empty date belong to the session above. Rows with the same date (and gi and
session type) become one session. build() only reads; run() saves.
"""
import csv
import io
import re
from collections import Counter
from datetime import date, datetime, timedelta

from . import repo

FIELDS = [
    ("", "Ignore"),
    ("date", "Date"),
    ("gi", "Gi / no-gi"),
    ("session_type", "Session type"),
    ("duration", "Length"),
    ("notes", "Notes"),
    ("injury", "Injury note"),
    ("drill", "Drilled"),
    ("spar_good", "Went well"),
    ("spar_bad", "Went poorly"),
    ("sub_good", "Subs landed"),
    ("sub_bad", "Subs conceded"),
    ("move", "Technique (1 per row)"),
    ("part", "Drilled or sparred"),
    ("outcome", "Result"),
    ("item_note", "Technique notes"),
    ("struggle", "Struggled with"),
]
FIELD_KEYS = {k for k, _ in FIELDS}
# list field -> (part, outcome, sub)
LIST_FIELDS = {
    "drill": ("drill", None, 0),
    "spar_good": ("spar", "good", 0),
    "spar_bad": ("spar", "bad", 0),
    "sub_good": ("spar", "good", 1),
    "sub_bad": ("spar", "bad", 1),
}
SP_MODES = {
    "recent": "Open if it came up in the last 8 weeks, otherwise marked solved",
    "open": "All open (they'll show up in Work on next)",
    "solved": "All marked solved (kept as history only)",
}
RECENT_DAYS = 56
MAX_BYTES = 5 * 1024 * 1024


class ImportError_(ValueError):
    pass


# ---------------------------------------------------------------- reading the file

def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def parse_csv(text: str) -> tuple[list[str], list[list[str]]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        raise ImportError_("The file is empty.")
    if text.startswith("PK\x03\x04") or "\x00" in text[:2000]:
        raise ImportError_("That looks like an Excel file. Save it as CSV first (File → Download / Save as → CSV).")
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim)]
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ImportError_("The file needs a header row and at least one row of data.")
    width = max(len(r) for r in rows)
    header = [h.strip() for h in rows[0]] + [""] * (width - len(rows[0]))
    header = [h or f"Column {i + 1}" for i, h in enumerate(header)]
    body = [[c.strip() for c in r] + [""] * (width - len(r)) for r in rows[1:]]
    return header, body


# ---------------------------------------------------------------- guessing columns

_GUESSES = [  # first match wins; checked against the lower-cased header
    ("injury", r"injur|niggle|pain|sore"),
    ("date", r"\bdate\b|\bday\b|\bwhen\b"),
    ("sub_bad", r"conceded|tapped by|got tapped|subs? against|caught in"),
    ("sub_good", r"(subs?|submissions?)\b.*\b(landed|got|hit|for|i did)|\blanded\b|tapped (them|people)|my subs|finishes|^\W*(subs?|submissions?)\W*$"),
    ("struggle", r"struggl|stuck|problem|issue|work on|improve|bottleneck|fix|challenge|difficult|weakness"),
    ("spar_bad", r"went (poorly|badly)|\bbad\b|poor|didn.?t work|mistake|negative|weak"),
    ("spar_good", r"went well|\bgood\b|worked|positive|success|strong"),
    ("part", r"drill.*spar|spar.*drill|drilled or|\bpart\b|\bcontext\b"),
    ("outcome", r"result|outcome|rating|\bscore\b"),
    ("item_note", r"technique notes?|details"),
    ("drill", r"drill|learn|taught|lesson|curriculum"),
    ("move", r"technique|\bmove|position"),
    ("gi", r"\bgi\b|no.?gi|uniform|kit"),
    ("session_type", r"\btype\b|class|session"),
    ("duration", r"duration|length|minutes|\bmins?\b|hours|\btime\b"),
    ("notes", r"note|comment|summary|thought|general|reflection"),
]


def guess_mapping(header: list[str], body: list[list[str]]) -> list[str]:
    out = []
    for h in header:
        hl = h.lower()
        out.append(next((k for k, pat in _GUESSES if re.search(pat, hl)), ""))
    # a column whose values are all gi / no-gi
    if "gi" not in out:
        for i, k in enumerate(out):
            vals = [r[i] for r in body if not is_blank(r[i])]
            if not k and vals and all(re.fullmatch(r"\W*(no.?)?gi\W*", v, re.I) for v in vals):
                out[i] = "gi"
                break
    # a column of dates with an unhelpful header
    if "date" not in out:
        for i, k in enumerate(out):
            vals = [r[i] for r in body[:20] if r[i]]
            if not k and vals and sum(parse_date(v, True) is not None for v in vals) >= len(vals) * 0.8:
                out[i] = "date"
                break
    # per-row layout: a technique column only makes sense with part/result; else it's a drilled list
    if "move" in out and not ({"part", "outcome", "item_note"} & set(out)):
        out = ["drill" if k == "move" else k for k in out]
    # one date column only
    seen = False
    for i, k in enumerate(out):
        if k == "date":
            if seen:
                out[i] = ""
            seen = True
    return out


# ---------------------------------------------------------------- cell parsers

_MONTH_FIX = re.compile(r"\bsept\b", re.I)
_FORMATS_TEXT = ["%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%a %d %b %Y", "%A %d %B %Y",
                 "%a %b %d %Y", "%A %B %d %Y", "%d %b %y", "%d %B %y", "%a %d %B %Y", "%A %d %b %Y"]
_FORMATS_DAYFIRST = ["%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y"]
_FORMATS_MONTHFIRST = ["%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y", "%m.%d.%Y", "%m.%d.%y"]


def parse_date(s: str, dayfirst: bool = True) -> date | None:
    s = (s or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    if re.fullmatch(r"\d{5}(\.0+)?", s):  # Excel serial number
        n = int(float(s))
        if 30000 < n < 70000:
            return date(1899, 12, 30) + timedelta(days=n)
        return None
    s = re.sub(r"\s+\d{1,2}:\d{2}(:\d{2})?(\s*[ap]m)?$", "", s, flags=re.I)  # trailing time
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = _MONTH_FIX.sub("Sep", s).replace(",", " ")
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in (_FORMATS_DAYFIRST if dayfirst else _FORMATS_MONTHFIRST) + _FORMATS_TEXT:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_gi(s: str, default: str) -> str:
    v = re.sub(r"[^a-z]", "", (s or "").lower())
    if not v:
        return default
    if "nogi" in v or v in ("ng", "no", "rashguard", "rashie", "shorts") or v.startswith("nogi"):
        return "nogi"
    if "gi" in v:
        return "gi"
    return default


def parse_minutes(s: str) -> int | None:
    v = (s or "").strip().lower()
    if not v:
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(:\d{2})?", v)
    if m:
        return int(m[1]) * 60 + int(m[2])
    h = re.search(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b", v)
    mins = re.search(r"(\d+)\s*(m|min|mins|minute|minutes)\b", v)
    if h or mins:
        total = (float(h[1]) * 60 if h else 0) + (int(mins[1]) if mins else 0)
        return round(total) or None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)", v)
    if m:
        n = float(m[1])
        return round(n * 60) if n <= 6 else round(n)  # "1.5" is hours, "90" is minutes
    return None


_GOOD = re.compile(r"\b(good|well|great|yes|y|worked|success\w*|win|won|hit|landed|clean|easy|ok)\b|✓|✔|👍|^\+|^[4-5](/5)?$", re.I)
_BAD = re.compile(r"\b(bad|poor\w*|badly|no|n|fail\w*|didn.?t|lost|struggl\w*|miss\w*|hard|wrong)\b|✗|✘|👎|^-|^[1-2](/5)?$", re.I)


def parse_outcome(s: str) -> str | None:
    v = (s or "").strip()
    if not v:
        return None
    bad, good = bool(_BAD.search(v)), bool(_GOOD.search(v))
    if bad and not good:
        return "bad"
    if good and not bad:
        return "good"
    return None


def parse_part(s: str, default: str) -> str:
    v = (s or "").lower()
    if re.search(r"spar|roll|live|comp|fight|positional", v):
        return "spar"
    if re.search(r"drill|class|technique|taught|learn", v):
        return "drill"
    return default


_BULLET = re.compile(r"^\s*(?:[-*•·–—>]+|\d+[.)])\s*")


_EMPTY = re.compile(r"^\W*(none( noted| today| really)?|nothing( noted)?|n/?a|nil|no|-+|unspecified|unknown|tbc|\?)\W*$", re.I)


def is_blank(cell: str) -> bool:
    return not (cell or "").strip() or bool(_EMPTY.match(cell))


def split_items(cell: str, commas: bool) -> list[str]:
    seps = r"[\n;•|]" + ("|," if commas else "")
    out = []
    for part in re.split(seps, cell or ""):
        part = _BULLET.sub("", part).strip(" .")
        if part and not is_blank(part):
            out.append(part[:500])
    return out


def _session_type(label: str, types: list[str], default: str) -> tuple[str, str]:
    """('Morning Class (end of syllabus)', types) -> ('Class', 'Morning Class (end of syllabus)')."""
    label = (label or "").strip()
    if not label:
        return default, ""
    low = label.lower()
    for t in types:
        if t.lower() == low:
            return t, ""
    found = []  # the type named first wins: "Morning Class (20 min drilling)" is a Class
    for t in types:
        m = re.search(r"\b" + re.escape(t.lower()) + r"\b", low)
        if m:
            found.append((m.start(), -len(t), t))
    if found:
        return min(found)[2], label
    if re.fullmatch(r"\W*session\W*", low):
        return default, ""
    return default, label


# ---------------------------------------------------------------- moves

def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


class Matcher:
    """Finds a move by name, ignoring case and punctuation. Ambiguous names don't match."""

    def __init__(self, conn, links: dict[str, int] | None = None):
        self.nodes = repo.load_nodes(conn)
        by: dict[str, list[int]] = {}
        for nid, n in self.nodes.items():
            by.setdefault(norm(n["name"]), []).append(nid)
        self.index = {}
        for k, ids in by.items():
            if len(ids) == 1:
                self.index[k] = ids[0]
            else:
                moves = [i for i in ids if self.nodes[i]["kind"] == "move"]
                if len(moves) == 1:
                    self.index[k] = moves[0]
        self.links = {k: v for k, v in (links or {}).items() if v in self.nodes}

    def __call__(self, text: str) -> int | None:
        k = norm(text)
        return self.links.get(k) or self.index.get(k)


# ---------------------------------------------------------------- building sessions

def build(conn, header, body, mapping: list[str], opts: dict, links: dict[str, int] | None = None) -> dict:
    """Turn rows into sessions ready for repo.save_session. Saves nothing."""
    match = Matcher(conn, links)
    cols: dict[str, list[int]] = {}
    for i, k in enumerate(mapping):
        if k in FIELD_KEYS and k:
            cols.setdefault(k, []).append(i)
    if "date" not in cols:
        raise ImportError_("Choose which column has the date.")
    dayfirst = opts.get("dayfirst", True)
    default_gi = opts.get("default_gi", "gi")
    default_type = opts.get("default_type", "Class")
    types = opts.get("types") or [default_type]
    default_part = opts.get("default_part", "drill")
    commas_opt = opts.get("commas", "auto")
    uses_semis = {i for i in range(len(header)) if any(re.search(r"[;\n•]", r[i]) for r in body)}

    def commas_for(key):
        if commas_opt == "auto":
            return not any(i in uses_semis for i in cols.get(key, []))
        return bool(commas_opt)

    def cells(row, key):
        return [row[i] for i in cols.get(key, []) if not is_blank(row[i])]

    def first(row, key):
        c = cells(row, key)
        return c[0] if c else ""

    sessions: dict[tuple, dict] = {}
    errors: list[tuple[int, str]] = []
    unmatched: Counter = Counter()
    shown: dict[str, str] = {}
    current = None
    n_rows = 0

    def add_item(sess, text, part, outcome, sub, note="", struggle=""):
        nid = match(text) if text else None
        if text and not nid:
            unmatched[norm(text)] += 1
            shown.setdefault(norm(text), text)
        sess["items"].append({
            "part": part, "outcome": outcome, "sub": sub, "node_id": nid,
            "description": "" if nid else text, "note": note, "struggle": struggle,
        })

    for rn, row in enumerate(body, start=2):  # row 1 is the header
        if not any(not is_blank(row[i]) for idxs in cols.values() for i in idxs):
            continue
        n_rows += 1
        raw_date = first(row, "date")
        if raw_date:
            d = parse_date(raw_date, dayfirst)
            if d is None:
                errors.append((rn, f"Couldn't read the date “{raw_date}”"))
                current = None
                continue
            if d > date.today() + timedelta(days=1):
                errors.append((rn, f"The date {d.isoformat()} is in the future"))
                current = None
                continue
            gi = parse_gi(first(row, "gi"), default_gi)
            label = first(row, "session_type")
            stype, extra = _session_type(label, types, default_type)
            key = (d.isoformat(), gi, stype.lower())
            if key not in sessions:
                sessions[key] = {"date": d.isoformat(), "gi": gi, "session_type": stype, "duration_min": None,
                                 "notes": [extra] if extra else [], "injury_note": [], "items": [], "rows": []}
            current = sessions[key]
        elif current is None:
            errors.append((rn, "No date on this row or the rows above it"))
            continue
        sess = current
        sess["rows"].append(rn)
        if sess["duration_min"] is None:
            for c in cells(row, "duration"):
                sess["duration_min"] = parse_minutes(c)
                if sess["duration_min"] is not None:
                    break
        for c in cells(row, "notes"):
            if c not in sess["notes"]:
                sess["notes"].append(c)
        for c in cells(row, "injury"):
            if c not in sess["injury_note"]:
                sess["injury_note"].append(c)
        for key, (part, outcome, sub) in LIST_FIELDS.items():
            for c in cells(row, key):
                for text in split_items(c, commas_for(key)):
                    add_item(sess, text, part, outcome, sub)
        struggles = cells(row, "struggle")
        move = first(row, "move")
        if "move" in cols:
            note = "\n".join(cells(row, "item_note"))
            if move or struggles:
                add_item(sess, move, parse_part(first(row, "part"), default_part),
                         parse_outcome(first(row, "outcome")), 0, note=note,
                         struggle="; ".join(struggles)[:500])
            elif note and note not in sess["notes"]:
                sess["notes"].append(note)
        else:
            for c in struggles:  # session-level "struggled with": sparring that went poorly
                for text in split_items(c, commas_for("struggle")):
                    add_item(sess, text, "spar", "bad", 0)
            for c in cells(row, "item_note"):
                if c not in sess["notes"]:
                    sess["notes"].append(c)

    out = []
    for s in sorted(sessions.values(), key=lambda s: s["date"]):
        s["notes"] = "\n".join(s["notes"])[:20000]
        s["injury_note"] = "\n".join(s["injury_note"])[:5000]
        out.append(s)
    existing = {r[0] for r in conn.execute("SELECT DISTINCT date FROM session")}
    skipped = [s for s in out if s["date"] in existing] if opts.get("skip_existing", True) else []
    keep = [s for s in out if s not in skipped]
    items = [i for s in keep for i in s["items"]]
    return {
        "sessions": keep, "skipped": skipped, "errors": errors, "n_rows": n_rows,
        "n_items": len(items), "n_matched": sum(1 for i in items if i["node_id"]),
        "n_sps": sum(1 for i in items if i["outcome"] == "bad" or i["struggle"]),
        "unmatched": [(shown[k], n) for k, n in unmatched.most_common()],
        "first_date": keep[0]["date"] if keep else None, "last_date": keep[-1]["date"] if keep else None,
    }


# ---------------------------------------------------------------- saving

def _sp_key(conn, item: dict):
    return ("n", item["node_id"]) if item.get("node_id") else ("t", norm(repo.sp_title_for(conn, item)))


def run(conn, built: dict, sp_mode: str = "recent") -> dict:
    """Save the sessions. Repeats of the same struggle share one sticking point,
    and join a matching open sticking point you already have."""
    sp_map: dict = {}
    for sp in conn.execute("SELECT id, node_id, title FROM sticking_point WHERE status!='solved' ORDER BY id"):
        k = ("n", sp["node_id"]) if sp["node_id"] else ("t", norm(sp["title"]))
        sp_map.setdefault(k, sp["id"])
    session_ids, new_sps = [], []
    last_seen: dict[int, str] = {}
    for s in built["sessions"]:
        raw_items = []
        for it in s["items"]:
            raw = dict(it)
            if raw["outcome"] == "bad" or raw["struggle"]:
                full = {**raw, "sub": raw["sub"] if raw["part"] == "spar" else 0}
                sp = sp_map.get(_sp_key(conn, full))
                if sp:
                    raw["sp_id"] = sp
            raw_items.append(raw)
        data = {k: s[k] for k in ("date", "gi", "session_type", "duration_min", "notes", "injury_note")}
        sid, created = repo.save_session(conn, {**data, "items": raw_items})
        session_ids.append(sid)
        new_sps += created
        for r in conn.execute(
                "SELECT i.*, o.sticking_point_id AS spid FROM item i JOIN sp_occurrence o ON o.item_id=i.id"
                " WHERE i.session_id=?", (sid,)):
            sp_map.setdefault(_sp_key(conn, dict(r)), r["spid"])
            last_seen[r["spid"]] = s["date"]
    cutoff = (date.today() - timedelta(days=RECENT_DAYS)).isoformat()
    solved = 0
    for sp in new_sps:
        seen = last_seen.get(sp, "")
        if sp_mode == "solved" or (sp_mode == "recent" and seen < cutoff):
            repo.set_sp_status(conn, sp, "solved", f"Imported from old notes; last came up {seen}")
            solved += 1
    return {"session_ids": session_ids, "sp_ids": new_sps, "n_solved": solved}


def undo(conn, session_ids: list[int], sp_ids: list[int]) -> int:
    n = 0
    for sid in session_ids:
        if conn.execute("SELECT 1 FROM session WHERE id=?", (sid,)).fetchone():
            repo.delete_session(conn, sid)
            n += 1
    with conn:
        for sp in sp_ids:
            used = conn.execute("SELECT 1 FROM sp_occurrence WHERE sticking_point_id=?", (sp,)).fetchone()
            if not used:
                conn.execute("DELETE FROM focus_check WHERE focus_id IN (SELECT id FROM focus WHERE sticking_point_id=?)", (sp,))
                conn.execute("DELETE FROM focus WHERE sticking_point_id=?", (sp,))
                conn.execute("DELETE FROM sp_status_log WHERE sticking_point_id=?", (sp,))
                conn.execute("DELETE FROM sticking_point WHERE id=?", (sp,))
    return n
