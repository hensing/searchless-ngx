"""Natural-language time ranges (German and English) → (created_after, created_before).

Deterministic patterns first (years, quarters, months, "last N months", "since …"),
then `dateparser` (also used by paperless itself) for "since <date>" phrases.
All functions take `today` explicitly so they are pure and easy to test.
"""
import re
from calendar import monthrange
from datetime import date, datetime, timedelta

Range = tuple[str, str]
EMPTY: Range = ("", "")

MONTHS = {
    # English
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
    # German
    "januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "mai": 5,
    "juni": 6, "juli": 7, "oktober": 10, "dezember": 12, "mär": 3, "okt": 10, "dez": 12,
}
_MONTH_RE = "|".join(sorted((re.escape(m) for m in MONTHS), key=len, reverse=True))


def _fmt(d: date) -> str:
    return d.strftime("%Y-%m-%d")


def _month_range(y: int, m: int) -> Range:
    return f"{y}-{m:02d}-01", f"{y}-{m:02d}-{monthrange(y, m)[1]}"


def _quarter_range(y: int, q: int) -> Range:
    start = (q - 1) * 3 + 1
    end = start + 2
    return f"{y}-{start:02d}-01", f"{y}-{end:02d}-{monthrange(y, end)[1]}"


def _shift_months(d: date, months: int) -> date:
    idx = d.year * 12 + (d.month - 1) - months
    y, m = divmod(idx, 12)
    m += 1
    return date(y, m, min(d.day, monthrange(y, m)[1]))


def _cap(after: str, before: str, today: date) -> Range:
    """Never end a range in the future."""
    before = min(before, _fmt(today))
    return after, before


def resolve_time_range(time_range: str, today: datetime) -> Range:
    tr = (time_range or "").strip().lower()
    if not tr:
        return EMPTY
    t = today.date() if isinstance(today, datetime) else today

    # Explicit year: "2024"
    if m := re.fullmatch(r"(?:year\s+|jahr\s+)?((?:19|20)\d{2})", tr):
        return f"{m.group(1)}-01-01", f"{m.group(1)}-12-31"

    # Year span: "2023-2024", "2023 bis 2024", "2023 to 2024"
    if m := re.fullmatch(r"((?:19|20)\d{2})\s*(?:-|–|bis|to|until)\s*((?:19|20)\d{2})", tr):
        a, b = sorted((m.group(1), m.group(2)))
        return f"{a}-01-01", f"{b}-12-31"

    # Quarters: "Q1 2024", "2024 Q1", "Q1/2024", "2024-Q1", "1. Quartal 2024", "erstes quartal 2024"
    if m := (re.fullmatch(r"q([1-4])\s*[/ -]?\s*((?:19|20)\d{2})", tr)
             or re.fullmatch(r"([1-4])\.?\s*quartal\s*((?:19|20)\d{2})", tr)):
        return _quarter_range(int(m.group(2)), int(m.group(1)))
    if m := re.fullmatch(r"((?:19|20)\d{2})\s*[/ -]?\s*q([1-4])", tr):
        return _quarter_range(int(m.group(1)), int(m.group(2)))

    # Month + year: "März 2025", "march 2025", "2025-03", "03/2025"
    if m := re.fullmatch(rf"({_MONTH_RE})\.?\s*((?:19|20)\d{{2}})", tr):
        return _month_range(int(m.group(2)), MONTHS[m.group(1)])
    if m := re.fullmatch(r"((?:19|20)\d{2})-(0?[1-9]|1[0-2])", tr):
        return _month_range(int(m.group(1)), int(m.group(2)))
    if m := re.fullmatch(r"(0?[1-9]|1[0-2])\s*/\s*((?:19|20)\d{2})", tr):
        return _month_range(int(m.group(2)), int(m.group(1)))

    # Relative: last/past N months/days/years — "letzte 6 monate", "past 30 days"
    if m := re.fullmatch(
        r"(?:last|past|previous|letzte[nr]?|vergangene[nr]?)\s+(\d{1,3})\s+"
        r"(months?|monate?n?|days?|tage?n?|years?|jahre?n?|weeks?|wochen?)", tr
    ):
        n, unit = int(m.group(1)), m.group(2)
        if unit.startswith(("month", "monat")):
            start = _shift_months(t, n)
        elif unit.startswith(("day", "tag")):
            start = t - timedelta(days=n)
        elif unit.startswith(("week", "woche")):
            start = t - timedelta(weeks=n)
        else:
            start = _shift_months(t, 12 * n)
        return _fmt(start), _fmt(t)

    # Calendar-relative phrases
    if any(p in tr for p in ("last year", "letztes jahr", "letzten jahr", "vorjahr", "previous year")):
        return f"{t.year - 1}-01-01", f"{t.year - 1}-12-31"
    if any(p in tr for p in ("this year", "dieses jahr", "aktuelles jahr", "current year", "laufendes jahr")):
        return f"{t.year}-01-01", _fmt(t)
    if any(p in tr for p in ("last month", "letzten monat", "letzter monat", "vormonat", "previous month")):
        prev = _shift_months(t.replace(day=1), 1)
        return _month_range(prev.year, prev.month)
    if any(p in tr for p in ("this month", "diesen monat", "aktueller monat", "current month")):
        return f"{t.year}-{t.month:02d}-01", _fmt(t)
    if any(p in tr for p in ("last quarter", "letztes quartal", "letzten quartal", "vorquartal", "previous quarter")):
        q = (t.month - 1) // 3  # 0-based current quarter
        return _quarter_range(t.year - 1, 4) if q == 0 else _quarter_range(t.year, q)
    if any(p in tr for p in ("this quarter", "dieses quartal", "aktuelles quartal", "current quarter")):
        q = (t.month - 1) // 3 + 1
        return _cap(*_quarter_range(t.year, q), t)

    # "since …" / "seit …": until today
    if m := re.fullmatch(r"(?:since|seit|ab)\s+(.+)", tr):
        rest = m.group(1).strip()
        if re.fullmatch(r"(?:19|20)\d{2}", rest):
            return f"{rest}-01-01", _fmt(t)
        if rest in MONTHS:  # "seit Januar" = since January of this year (or last, if in the future)
            mo = MONTHS[rest]
            y = t.year if mo <= t.month else t.year - 1
            return f"{y}-{mo:02d}-01", _fmt(t)
        sub = resolve_time_range(rest, today)
        if sub != EMPTY:
            return sub[0], _fmt(t)
        parsed = _dateparse(rest, today)
        if parsed:
            return _fmt(parsed), _fmt(t)

    return EMPTY


def _dateparse(text: str, today: datetime):
    try:
        import dateparser
    except ImportError:  # pragma: no cover
        return None
    base = today if isinstance(today, datetime) else datetime.combine(today, datetime.min.time())
    dt = dateparser.parse(
        text,
        languages=["de", "en"],
        settings={"RELATIVE_BASE": base, "PREFER_DATES_FROM": "past", "DATE_ORDER": "DMY"},
    )
    return dt.date() if dt else None
