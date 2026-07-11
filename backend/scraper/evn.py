"""Parser for Електроразпределение Юг (EVN) planned-outage announcements.

EVN announcements follow a stable sentence pattern:

    На 10.07.2026 г. от 09:00 ч. до 16:30 ч., поради извършване на
    неотложни ремонтни дейности..., ще бъде прекъснато
    електрозахранването в района на: гр. Пловдив – кв. Тракия, ул. ...

The parser is deliberately MARKUP-AGNOSTIC: it strips the HTML to plain
text and extracts announcements by that sentence pattern with a regex.
This survives site re-styling as long as the wording stays the same —
which is the stable part of such pages (see plan, "Технически бележки").

NOTE (Phase 0): the live page at elyug.bg could not be inspected from the
development environment (network policy). Before enabling scheduled
scraping, verify against production HTML and check robots.txt / terms of
use. Until then use the manual fallback: `python -m scraper.ingest`.
"""

import re
from datetime import datetime

import requests
from bs4 import BeautifulSoup

from .base import PlannedOutageRecord

PROVIDER_ID = "evn"

ANNOUNCEMENT_RE = re.compile(
    r"на\s+(?P<date>\d{1,2}\.\d{1,2}\.\d{4})\s*(?:г\.)?\s*"
    r"от\s+(?P<start>\d{1,2}[:.]\d{2})\s*(?:ч\.?|часа)?\s*"
    r"до\s+(?P<end>\d{1,2}[:.]\d{2})\s*(?:ч\.?|часа)?\s*[,]?\s*"
    r"(?:поради\s+(?P<reason>.+?)\s*[,]?\s*)?"
    r"ще\s+бъде\s+прекъснато\s+електрозахранването\s+(?:в\s+района\s+на|на\s+клиентите\s+в)\s*:?\s*"
    r"(?P<places>.+?)(?=\s+на\s+\d{1,2}\.\d{1,2}\.\d{4}|\Z)",
    re.IGNORECASE | re.DOTALL,
)

_PLACE_SEPARATORS = re.compile(r"\s+[–—]\s+|\s*:\s+")


def _parse_time(date_str: str, time_str: str) -> datetime:
    return datetime.strptime(f"{date_str} {time_str.replace('.', ':')}", "%d.%m.%Y %H:%M")


def split_places(places: str) -> tuple[str, str]:
    """Split 'гр. Пловдив – кв. Тракия, ул. Съединение' into
    (city, area_text). Falls back to first-comma split when no dash."""
    places = " ".join(places.split())
    parts = _PLACE_SEPARATORS.split(places, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(" ,;"), parts[1].strip(" ,;.")
    head, _, rest = places.partition(",")
    return head.strip(" ,;"), rest.strip(" ,;.") or head.strip(" ,;")


def parse_planned_outages(
    html: str, source_url: str | None = None
) -> list[PlannedOutageRecord]:
    soup = BeautifulSoup(html, "html.parser")
    # Prefer per-block parsing (each announcement usually sits in its own
    # <p>/<li>), which keeps area_text free of surrounding page text. If the
    # markup is unexpected, fall back to the whole-page text.
    blocks = [el.get_text(" ", strip=True) for el in soup.find_all(["p", "li", "td"])]
    records = _parse_blocks(blocks, source_url)
    if not records:
        records = _parse_blocks([soup.get_text(" ", strip=True)], source_url)
    if not records:
        # The elyug map now uses a label/table format (Област / КЕЦ / Адрес(и)
        # / Срок / Дата(и)) instead of the sentence pattern above. Fall back to
        # that parser so manual ingestion and scraping handle both.
        from .elyug_map import parse_map_outages

        records = parse_map_outages(html, source_url)
    return records


def _parse_blocks(
    blocks: list[str], source_url: str | None
) -> list[PlannedOutageRecord]:
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for block in blocks:
        for m in ANNOUNCEMENT_RE.finditer(block):
            try:
                start = _parse_time(m.group("date"), m.group("start"))
                end = _parse_time(m.group("date"), m.group("end"))
            except ValueError:
                continue
            city, area_text = split_places(m.group("places"))
            key = (city, area_text, start)
            if key in seen:
                continue
            seen.add(key)
            reason = m.group("reason")
            records.append(
                PlannedOutageRecord(
                    provider=PROVIDER_ID,
                    city=city,
                    area_text=area_text,
                    start_time=start,
                    end_time=end,
                    reason=reason.strip() if reason else None,
                    source_url=source_url,
                    raw_text=" ".join(m.group(0).split()),
                )
            )
    return records


def fetch_planned_outages(url: str, timeout: int = 30) -> list[PlannedOutageRecord]:
    resp = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "spira-li/0.1 (planned outage checker)"},
    )
    resp.raise_for_status()
    return parse_planned_outages(resp.text, source_url=url)
