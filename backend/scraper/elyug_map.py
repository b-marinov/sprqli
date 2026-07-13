"""Scraper for the elyug.bg planned-outage "map" data.

The public page https://www.elyug.bg/Customers/Planned_shutdowns.aspx is only a
CMS wrapper; the actual outage list lives in an embedded legacy iframe
(``/oldservices/ec_ep/abschaltung_bg/abschaltung.asp``) that is a plain HTML
image-map of Bulgaria. Clicking a region navigates to a static per-region page
``abschaltung{1..9}.asp`` (windows-1251) — one page per ЕР-Юг province:

    1 Бургас   2 Кърджали  3 Пазарджик  4 Пловдив     5 Сливен
    6 Смолян   7 Стара Загора          8 Хасково      9 Ямбол

Each page is a flat run of ``<tr><td>label</td><td>value</td></tr>`` groups with
the fields ``Област`` / ``КЕЦ`` / ``Адрес(и)`` / ``Срок на изключването от / до``
/ ``Дата(и) на изключването``. This module splits a page into per-entry field
groups (``_group_entries``) and hands each entry's free-form ``Адрес(и)`` prose
to the local LLM extractor (``scraper.llm_extract``), which returns structured
records. Extraction of the messy prose is the LLM's job; splitting the page and
de-duplicating across regions stays here.

``parse_map_outages`` works on pasted text (manual ingestion) or page HTML.
``fetch_map_outages`` scrapes the 9 live region pages.
"""

import logging
import re

import requests
from bs4 import BeautifulSoup

from .base import PlannedOutageRecord
from .llm_extract import extract_outages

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


def _to_text(source: str) -> str:
    """Accept HTML or plain text; return plain text with labels intact.

    ``<script>``/``<style>`` are dropped first so leaked classic-ASP source
    (e.g. ``Recordset1.Fields.Item(...)``) never pollutes the extracted text."""
    if re.search(r"<[a-zA-Z/]", source):
        soup = BeautifulSoup(source, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        return soup.get_text(" ", strip=True)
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


def parse_map_outages(
    source: str, source_url: str | None = None
) -> list[PlannedOutageRecord]:
    """Parse page HTML or pasted text into outage records via the LLM extractor.

    Entries whose ``Адрес(и)`` the LLM cannot process are skipped (logged in
    ``llm_extract``); records are de-duplicated across entries."""
    text = _to_text(source)
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for entry in _group_entries(text):
        address = entry.get("address", "")
        if not address:
            continue
        for rec in extract_outages(
            address,
            region=entry.get("region") or None,
            kec=entry.get("kec") or None,
            source_url=source_url,
            term=entry.get("term") or None,
            dates=entry.get("dates") or None,
        ):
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
