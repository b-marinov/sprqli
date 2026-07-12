"""Parser + scraper for the elyug.bg planned-outage "map" data.

The public page https://www.elyug.bg/Customers/Planned_shutdowns.aspx is only a
CMS wrapper; the actual outage list lives in an embedded legacy iframe
(``/oldservices/ec_ep/abschaltung_bg/abschaltung.asp``) that is a plain HTML
image-map of Bulgaria. Clicking a region navigates to a static per-region page
``abschaltung{1..9}.asp`` (windows-1251) — one page per ЕР-Юг province:

    1 Бургас   2 Кърджали  3 Пазарджик  4 Пловдив     5 Сливен
    6 Смолян   7 Стара Загора          8 Хасково      9 Ямбол

Each page is a flat run of ``<tr><td>label</td><td>value</td></tr>`` groups with
the fields ``Област`` / ``КЕЦ`` / ``Адрес(и)`` / ``Срок на изключването от / до``
/ ``Дата(и) на изключването`` (the last two labels arrive as HTML numeric
entities, which BeautifulSoup decodes). A date is a range ``D.M.YYYY до D.M.YYYY``
(single-day = same date twice); a multi-day range is expanded into one record per
day, skipping weekends when the entry says "само в работни дни".

The address text is highly variable — a clean ``С. ТОПОЛОВО, ОБЛ. ПЛОВДИВ``, a
plain street list, prose, or a place name with no ``с./гр.`` prefix — so we keep
the *whole* address as ``area_text`` (that is what makes street/village
containment matching work) and fall back ``city`` to the province when no
settlement can be extracted, rather than dropping the entry.

``parse_map_outages`` works on pasted text (manual ingestion) or page HTML.
``fetch_map_outages`` scrapes the 9 live region pages.
"""

import logging
import re
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup

from .base import PlannedOutageRecord

logger = logging.getLogger(__name__)

PROVIDER_ID = "evn"

# User-facing source link stored on each record (the legacy .asp pages are not
# meant to be opened directly).
PUBLIC_PAGE_URL = "https://www.elyug.bg/Customers/Planned_shutdowns.aspx"
# Base path of the per-region pages; the 9 region pages hang off it.
DEFAULT_BASE_URL = "https://www.elyug.bg/oldservices/ec_ep/abschaltung_bg/"
REGION_COUNT = 9
PAGE_ENCODING = "windows-1251"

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
# Type words that may trail a fallback settlement name ("С. СТРЯМА УЛ. ..." ->
# name "Стряма", not "Стряма Ул").
_TRAILING_TYPE_WORDS = {"ул", "бул", "кв", "жк", "бл", "пл", "ж"}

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
    """Best-effort settlement ("с. Тополово" / "гр. Пловдив") from the address.

    Returns None when no ``гр./с.`` token is present (caller falls back to the
    province)."""
    m = _SETTLEMENT_RE.search(address)
    if m:
        return f"{m.group(1).lower()}. {_titlecase_bg(m.group(2).strip())}"
    matches = list(_SETTLEMENT_FALLBACK_RE.finditer(address))
    if not matches:
        return None
    m = matches[-1]
    tokens = m.group(2).split()
    # Drop a trailing type word so "С. СТРЯМА УЛ. ..." -> "Стряма".
    while len(tokens) > 1 and tokens[-1].lower().strip(".") in _TRAILING_TYPE_WORDS:
        tokens.pop()
    return f"{m.group(1).lower()}. {_titlecase_bg(' '.join(tokens))}"


def _extract_area_text(address: str) -> str:
    """The full affected-address text. Kept whole (not just the settlement) so
    street/village containment matching in ``app.matching`` finds any place
    named in the announcement."""
    return " ".join(address.split()).strip(" ,.")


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
    region = entry.get("region") or None
    # Never drop an entry: when no settlement is in the address, fall back to the
    # province so the outage still surfaces (matched via area_text containment).
    city = _extract_city(address) or (_titlecase_bg(region) if region else None)
    if not city:
        return []
    area_text = _extract_area_text(address)
    reason = _extract_reason(address)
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


def region_page_urls(base_url: str = DEFAULT_BASE_URL) -> list[str]:
    base = base_url.rstrip("/")
    return [f"{base}/abschaltung{n}.asp" for n in range(1, REGION_COUNT + 1)]


def fetch_map_outages(
    base_url: str = DEFAULT_BASE_URL, timeout: int = 30
) -> list[PlannedOutageRecord]:
    """Scrape planned outages from the 9 live ЕР-Юг region pages.

    Each ``abschaltung{N}.asp`` page is a plain (windows-1251) GET — no session
    or postback needed. Failures on one region are logged and skipped so the
    rest still return. Records are de-duplicated across regions.
    """
    session = requests.Session()
    session.headers.update(_HEADERS)
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for url in region_page_urls(base_url):
        try:
            resp = session.get(url, timeout=timeout)
            resp.raise_for_status()
        except requests.RequestException:
            logger.exception("elyug: failed to fetch %s", url)
            continue
        html = resp.content.decode(PAGE_ENCODING, errors="replace")
        for rec in parse_map_outages(html, source_url=PUBLIC_PAGE_URL):
            key = (rec.city, rec.area_text, rec.start_time)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records
