"""Scraper for ВиК (water) planned interruptions from vik.bg/maintenance.

The page (ВиК Пловдив) is a small HTML page of free-form prose notices:

    „на 15.07.2026 г. (сряда), поради изграждане на нови водопроводни връзки …
     на ул. 'Доктор Г.М. Димитров' … водоподаването в района ще бъде нарушено
     за времето от 09:00ч. до 17:00ч."

Same shape as the electricity announcements (date + reason + streets/zones +
time window), so extraction reuses ``llm_extract`` with a water-aware prompt and
a default city of Пловдив (the operator's seat) when a notice names none.
"""

import logging
import re

import requests
from bs4 import BeautifulSoup

from .base import PlannedOutageRecord
from .llm_extract import extract_outages

logger = logging.getLogger(__name__)

PROVIDER_ID = "vik_plovdiv"
DEFAULT_URL = "https://www.vik.bg/maintenance/"
DEFAULT_CITY = "гр. Пловдив"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "bg,en;q=0.9",
}

# Each notice starts with "на <DD.MM.YYYY>"; a block runs until the next such
# start (or end of text), keeping the whole sentence incl. both times.
_NOTICE_START = re.compile(r"на\s+\d{1,2}\.\d{1,2}\.\d{4}")

WATER_SYSTEM_PROMPT = (
    "Ти извличаш структурирани данни за планови прекъсвания на ВОДАТА от "
    "обявления на ВиК (водоснабдяване) на български език. За всяко прекъсване "
    "върни:\n"
    "- settlement: населеното място. Ако обявлението НЕ посочва населено място, "
    "остави го празно (ще се приеме Пловдив по подразбиране).\n"
    "- area: засегнатите улици / квартали / зони (напр. 'ул. Рая', "
    "'район Тракия').\n"
    "- reason: причината (авария, ремонт, изграждане на водопровод…).\n"
    "- date_from, date_to: YYYY-MM-DD (еднакви за един ден).\n"
    "- time_from, time_to: HH:MM, 24-часов (напр. 'от 09:00ч. до 17:00ч.').\n"
    "- working_days_only: true само ако пише 'само в работни дни'.\n"
    "Не измисляй дати или часове — копирай ги от текста."
)


def _to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text(" ", strip=True)


def _split_announcements(text: str) -> list[str]:
    """Split the page text into one block per notice."""
    starts = [m.start() for m in _NOTICE_START.finditer(text)]
    blocks: list[str] = []
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(text)
        block = " ".join(text[s:end].split())
        # Keep only real notices (mention water supply + a time).
        if "водоподав" in block.lower() and ":" in block:
            blocks.append(block)
    return blocks


def fetch_water_outages(
    url: str = DEFAULT_URL, timeout: int = 30
) -> list[PlannedOutageRecord]:
    """Fetch and parse the ВиК water-interruption notices."""
    resp = requests.get(url, headers=_HEADERS, timeout=timeout)
    resp.raise_for_status()
    text = _to_text(resp.text)
    records: list[PlannedOutageRecord] = []
    seen: set[tuple] = set()
    for block in _split_announcements(text):
        for rec in extract_outages(
            block,
            source_url=url,
            system_prompt=WATER_SYSTEM_PROMPT,
            default_city=DEFAULT_CITY,
            provider=PROVIDER_ID,
            utility="water",
        ):
            key = (rec.city, rec.area_text, rec.start_time)
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records
