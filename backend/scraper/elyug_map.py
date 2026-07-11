"""Parser for the elyug.bg *map/label* format of planned outages.

The interactive map on https://www.elyug.bg/Customers/Planned_shutdowns.aspx
(a Telerik UI for ASP.NET AJAX control) shows, per clicked region, a
label→value block:

    Област                       ПЛОВДИВ
    КЕЦ                          NR-PS Пловдив-Aсеновград
    Адрес(и)                     ПОРАДИ ИЗВЪРШВАНЕ НА КАСТРЕНЕ ... ОТ 13.07.2026Г.
                                 ДО 17.07.2026Г. ОТ 08:00Ч. ДО 17:00Ч. САМО В
                                 РАБОТНИ ДНИ. С. ТОПОЛОВО, ОБЛ. ПЛОВДИВ
    Срок на изключването от / до 08:00 - 17:00
    Дата(и) на изключването      13.7.2026 до 17.7.2026

This differs from the older free-text sentence format handled by
``scraper.evn``: it is label-based, the settlement is buried in the address
text, and the date is a *range* (or list) rather than a single day. A
multi-day range is expanded into one record per day — skipping weekends when
the entry says "само в работни дни".

``parse_map_outages`` works on either the pasted text (manual ingestion) or
the page HTML (auto-scrape). ``fetch_map_outages`` is the live scraper.
"""

import logging
import re
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup

from .base import PlannedOutageRecord

logger = logging.getLogger(__name__)

PROVIDER_ID = "evn"

# Field labels, in the order they appear. Each label's value is the text up to
# the next label (or end of input). "Област" (the full word) does not collide
# with the "обл." abbreviation used inside the address text.
_LABEL_RE = re.compile(
    r"(?P<region>Област)"
    r"|(?P<kec>КЕЦ)"
    r"|(?P<address>Адрес\(и\))"
    r"|(?P<term>Срок\s+на\s+изключването(?:\s+от\s*/\s*до)?)"
    r"|(?P<dates>Дата\(и\)\s+на\s+изключването)",
    re.IGNORECASE,
)

# Times use ":" ("08:00"); dates use "." ("13.07.2026"). Keeping the time
# pattern colon-only means date digits are never mistaken for a time.
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")
_DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")

# Settlement immediately before ", обл." — the strongest signal for the town,
# e.g. "С. ТОПОЛОВО, ОБЛ. ПЛОВДИВ" -> type "с", name "ТОПОЛОВО".
_SETTLEMENT_RE = re.compile(r"\b(гр|с)\.\s*([^,\d]+?)\s*,\s*обл\.", re.IGNORECASE)
# Fallback: any "гр./с. Name" token (last one wins).
_SETTLEMENT_FALLBACK_RE = re.compile(r"\b(гр|с)\.\s*([А-Яа-яA-Za-z][^,\.\d]*)", re.IGNORECASE)

_WORKING_DAYS_RE = re.compile(r"само\s+в\s+работни\s+дни", re.IGNORECASE)
# Markers at which the reason text stops (start of the date/time run).
_REASON_CUT_RES = [
    re.compile(r"\bот\s+\d{1,2}\.\d{1,2}\.\d{4}", re.IGNORECASE),  # "от 13.07.2026"
    re.compile(r"\bот\s+\d{1,2}:\d{2}", re.IGNORECASE),  # "от 08:00"
    re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}"),  # bare date
]


def _to_text(source: str) -> str:
    """Accept HTML or plain text; return plain text with labels intact."""
    if re.search(r"<[a-zA-Z/]", source):
        return BeautifulSoup(source, "html.parser").get_text(" ", strip=True)
    return source


def _group_entries(text: str) -> list[dict[str, str]]:
    """Split the text into per-region entries keyed by field name."""
    matches = list(_LABEL_RE.finditer(text))
    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for i, m in enumerate(matches):
        key = m.lastgroup
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        value = " ".join(text[start:end].split()).strip(" \t:–—-")
        # A repeated field means a new entry has begun.
        if key in current:
            entries.append(current)
            current = {}
        current[key] = value
    if current:
        entries.append(current)
    return entries


def _titlecase_bg(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split())


def _extract_city(address: str) -> str | None:
    m = _SETTLEMENT_RE.search(address)
    if not m:
        matches = list(_SETTLEMENT_FALLBACK_RE.finditer(address))
        m = matches[-1] if matches else None
    if not m:
        return None
    kind = m.group(1).lower()  # "гр" | "с"
    return f"{kind}. {_titlecase_bg(m.group(2).strip())}"


def _extract_area_text(address: str) -> str:
    """The settlement clause (town + province) if found, else the whole
    address. Kept focused so street/quarter matching stays meaningful."""
    m = _SETTLEMENT_RE.search(address) or (
        list(_SETTLEMENT_FALLBACK_RE.finditer(address)) or [None]
    )[-1]
    if m:
        return address[m.start():].strip(" ,.")
    return address.strip()


def _extract_reason(address: str) -> str | None:
    cut = len(address)
    for pat in _REASON_CUT_RES:
        m = pat.search(address)
        if m:
            cut = min(cut, m.start())
    reason = address[:cut]
    reason = re.sub(r"^\s*поради\s+", "", reason, flags=re.IGNORECASE)
    reason = " ".join(reason.split()).strip(" ,.")
    return reason or None


def _extract_times(*sources: str) -> tuple[tuple[int, int], tuple[int, int]] | None:
    for src in sources:
        if not src:
            continue
        found = _TIME_RE.findall(src)
        if len(found) >= 2:
            (sh, sm), (eh, em) = found[0], found[1]
            return (int(sh), int(sm)), (int(eh), int(em))
    return None


def _extract_dates(dates_field: str, address: str) -> tuple[list[date], bool]:
    """Return (dates, is_range). Prefers the 'Дата(и)' field; falls back to the
    'от … до …' dates inside the address."""
    source = dates_field if _DATE_RE.search(dates_field or "") else address
    raw = _DATE_RE.findall(source)
    dates = [date(int(y), int(mo), int(d)) for d, mo, y in raw]
    is_range = bool(re.search(r"\bдо\b", source, re.IGNORECASE)) and len(dates) >= 2
    return dates, is_range


def _expand(
    dates: list[date],
    is_range: bool,
    times: tuple[tuple[int, int], tuple[int, int]] | None,
    working_only: bool,
) -> list[tuple[datetime, datetime]]:
    (sh, sm), (eh, em) = times if times else ((0, 0), (23, 59))
    if is_range and len(dates) >= 2:
        days = []
        day = min(dates)
        last = max(dates)
        while day <= last:
            days.append(day)
            day += timedelta(days=1)
    else:
        days = dates

    windows: list[tuple[datetime, datetime]] = []
    for day in days:
        if working_only and day.weekday() >= 5:  # Sat/Sun
            continue
        start = datetime(day.year, day.month, day.day, sh, sm)
        end = datetime(day.year, day.month, day.day, eh, em)
        if end < start:  # overnight window
            end += timedelta(days=1)
        windows.append((start, end))
    return windows


def _entry_to_records(
    entry: dict[str, str], source_url: str | None
) -> list[PlannedOutageRecord]:
    address = entry.get("address", "")
    if not address:
        return []
    city = _extract_city(address)
    if not city:
        return []
    area_text = _extract_area_text(address)
    reason = _extract_reason(address)
    region = entry.get("region") or None
    kec = entry.get("kec") or None
    times = _extract_times(entry.get("term", ""), address)
    dates, is_range = _extract_dates(entry.get("dates", ""), address)
    if not dates:
        return []
    working_only = bool(_WORKING_DAYS_RE.search(address))

    records = []
    for start, end in _expand(dates, is_range, times, working_only):
        records.append(
            PlannedOutageRecord(
                provider=PROVIDER_ID,
                city=city,
                area_text=area_text,
                start_time=start,
                end_time=end,
                reason=reason,
                source_url=source_url,
                raw_text=address,
                region=region,
                kec=kec,
            )
        )
    return records


def parse_map_outages(
    source: str, source_url: str | None = None
) -> list[PlannedOutageRecord]:
    text = _to_text(source)
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for entry in _group_entries(text):
        for rec in _entry_to_records(entry, source_url):
            key = (rec.city, rec.area_text, rec.start_time)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records


# --- Live scraper -----------------------------------------------------------

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "bg,en;q=0.9",
}

_HIDDEN_FIELDS = ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION")


def _hidden_fields(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    for name in _HIDDEN_FIELDS:
        el = soup.find("input", {"name": name})
        if el and el.get("value") is not None:
            fields[name] = el["value"]
    return fields


def _fetch_via_postback(
    session: requests.Session,
    url: str,
    html: str,
    event_targets: list[str],
    timeout: int,
) -> list[PlannedOutageRecord]:
    """ASP.NET async-postback fallback: re-POST the WebForms page per region.

    The exact ``__EVENTTARGET`` control name(s) must be supplied once observed
    from a real page (blocked from the dev sandbox). With none provided this is
    a no-op that logs a clear warning rather than guessing.
    """
    if not event_targets:
        logger.warning(
            "elyug: GET returned no entries and no postback event_targets are "
            "configured; cannot scrape the map via async postback. Capture the "
            "region click in DevTools and pass event_targets."
        )
        return []
    base = _hidden_fields(html)
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for target in event_targets:
        payload = {**base, "__EVENTTARGET": target, "__EVENTARGUMENT": ""}
        try:
            resp = session.post(url, data=payload, timeout=timeout)
            resp.raise_for_status()
        except requests.RequestException:
            logger.exception("elyug: postback failed for target %s", target)
            continue
        for rec in parse_map_outages(resp.text, source_url=url):
            key = (rec.city, rec.area_text, rec.start_time)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records


def fetch_map_outages(
    url: str, timeout: int = 30, event_targets: list[str] | None = None
) -> list[PlannedOutageRecord]:
    """Scrape planned outages from the live elyug map page.

    Primary path: GET the page and parse it — sufficient when all regions'
    entries are rendered in the HTML. Fallback: ASP.NET async postback per
    region (see ``_fetch_via_postback``).
    """
    session = requests.Session()
    session.headers.update(_HEADERS)
    resp = session.get(url, timeout=timeout)
    resp.raise_for_status()
    records = parse_map_outages(resp.text, source_url=url)
    if records:
        return records
    return _fetch_via_postback(session, url, resp.text, event_targets or [], timeout)
