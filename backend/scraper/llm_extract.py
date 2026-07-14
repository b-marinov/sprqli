"""LLM-based extraction of planned-outage records from EVN address prose.

The ``Адрес(и)`` field on the elyug region pages is free-form Bulgarian prose
(reason + dates + times + a settlement, often mixed with a long list of company
names). Regex cannot reliably pull the affected settlement out of that — e.g.
``…ЗАХРАНВАЩИ СЕ ОТ ТП 5 ЯГОДОВО, ВИВАКОМ … ЕАД, …`` names Ягодово only
mid-sentence with no ``с./гр.`` prefix. A local LLM (Ollama) reads the prose and
returns structured fields; deterministic code does the calendar arithmetic.

Division of labour:
  * the model returns date *boundaries* (``date_from``/``date_to``/
    ``working_days_only``) — LLMs are unreliable at enumerating days;
  * ``_expand_range`` turns those boundaries into one record per day here.

Resilience: any failure (Ollama unreachable, timeout, malformed output) makes
``extract_outages`` return ``[]`` and log a warning — the entry is skipped, never
crashing the scrape. There is deliberately no regex fallback.
"""

import json
import logging
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from app.config import settings

from .base import PlannedOutageRecord

logger = logging.getLogger(__name__)

PROVIDER_ID = "evn"

# JSON schema handed to Ollama's structured-output `format`, so the model must
# return schema-valid JSON rather than free text.
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "outages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "settlement": {"type": "string"},
                    "area": {"type": "string"},
                    "reason": {"type": "string"},
                    "date_from": {"type": "string"},
                    "date_to": {"type": "string"},
                    "time_from": {"type": "string"},
                    "time_to": {"type": "string"},
                    "working_days_only": {"type": "boolean"},
                },
                "required": [
                    "settlement", "area", "reason", "date_from",
                    "date_to", "time_from", "time_to", "working_days_only",
                ],
            },
        }
    },
    "required": ["outages"],
}

SYSTEM_PROMPT = (
    "Ти извличаш структурирани данни за планови прекъсвания на тока от "
    "обявления на EVN (ЕР Юг) на български език. За всяко прекъсване върни:\n"
    "- settlement: населеното място, напр. 'с. Ягодово' или 'гр. Пловдив'. "
    "Разпознай го дори когато е записано като 'ТП 5 ЯГОДОВО' в средата на "
    "изречение или без представка 'с./гр.'.\n"
    "- area: засегнатите улици / трафопост / квартал.\n"
    "- reason: причината за прекъсването.\n"
    "- date_from, date_to: във формат YYYY-MM-DD (еднакви за един ден).\n"
    "- time_from, time_to: във формат HH:MM, 24-часов.\n"
    "- working_days_only: true само ако текстът казва 'само в работни дни'.\n"
    "Датите и часовете може да са в самия текст ИЛИ в отделни редове "
    "'Срок на изключването' / 'Дата(и) на изключването' — използвай ги. "
    "Преобразувай дати като '13.7.2026' към формат YYYY-MM-DD.\n"
    "ИГНОРИРАЙ списъците с имена на фирми (ЕАД, ООД, ЕООД) — те не са места. "
    "Не измисляй дати или часове — копирай ги от текста."
)


def extract_outages(
    address_blob: str,
    region: str | None = None,
    kec: str | None = None,
    source_url: str | None = None,
    term: str | None = None,
    dates: str | None = None,
    system_prompt: str | None = None,
    default_city: str | None = None,
    provider: str = PROVIDER_ID,
    utility: str = "power",
) -> list[PlannedOutageRecord]:
    """Extract structured outage records from one entry.

    ``address_blob`` is the free-form ``Адрес(и)`` prose. ``term`` / ``dates``
    are the entry's separate ``Срок на изключването`` / ``Дата(и)`` label
    values — on many region pages the dates live there rather than in the prose,
    so they are handed to the model too.

    Returns an empty list (and logs a warning) on any LLM/parse failure so a
    single bad entry never aborts the scrape.
    """
    blob = (address_blob or "").strip()
    if not blob:
        return []
    message = _build_message(blob, term, dates)
    try:
        data = _ollama_chat(message, system_prompt or SYSTEM_PROMPT)
    except Exception:
        logger.warning(
            "LLM extract failed (region=%s): %.80s", region, blob, exc_info=True
        )
        return []
    try:
        return _map_outages(
            data, region, kec, source_url, raw_text=blob,
            default_city=default_city, provider=provider, utility=utility,
        )
    except (KeyError, ValueError, TypeError):
        logger.warning(
            "LLM returned unmappable data (region=%s): %.200s", region, data
        )
        return []


def _build_message(blob: str, term: str | None, dates: str | None) -> str:
    """Combine the address prose with the entry's separate Срок/Дата fields so
    the model sees the dates even when they are not in the prose."""
    parts = [blob]
    if term and term.strip():
        parts.append(f"Срок на изключването: {term.strip()}")
    if dates and dates.strip():
        parts.append(f"Дата(и) на изключването: {dates.strip()}")
    return "\n".join(parts)


def _ollama_chat(blob: str, system_prompt: str = SYSTEM_PROMPT) -> dict:
    """POST the blob to Ollama's chat API and return the parsed JSON content.

    ``think`` is disabled because the default model is a reasoning model whose
    hidden thinking otherwise consumes the token budget and stalls the call.
    """
    payload = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": blob},
        ],
        "format": OUTPUT_SCHEMA,
        "stream": False,
        "think": False,
        "options": {"temperature": 0},
    }
    req = urllib.request.Request(
        settings.ollama_url.rstrip("/") + "/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=settings.llm_extract_timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return json.loads(body["message"]["content"])


def _map_outages(
    data: dict,
    region: str | None,
    kec: str | None,
    source_url: str | None,
    raw_text: str,
    default_city: str | None = None,
    provider: str = PROVIDER_ID,
    utility: str = "power",
) -> list[PlannedOutageRecord]:
    records: list[PlannedOutageRecord] = []
    for outage in data["outages"]:
        settlement = (outage.get("settlement") or "").strip() or (default_city or "")
        if not settlement:
            continue
        area = (outage.get("area") or "").strip() or settlement
        reason = (outage.get("reason") or "").strip() or None
        try:
            windows = _expand_range(
                outage["date_from"],
                outage["date_to"],
                outage.get("time_from"),
                outage.get("time_to"),
                bool(outage.get("working_days_only")),
            )
        except (KeyError, ValueError, TypeError):
            # Missing/invalid dates on this outage — skip it, keep the rest.
            logger.warning(
                "skipping outage with bad dates (%s): %.60s",
                settlement, outage,
            )
            continue
        for start, end in windows:
            records.append(
                PlannedOutageRecord(
                    provider=provider,
                    city=settlement,
                    area_text=area,
                    start_time=start,
                    end_time=end,
                    reason=reason,
                    source_url=source_url,
                    raw_text=raw_text,
                    region=region,
                    kec=kec,
                    utility=utility,
                )
            )
    return records


def _expand_range(
    date_from: str,
    date_to: str,
    time_from: str | None,
    time_to: str | None,
    working_days_only: bool,
) -> list[tuple[datetime, datetime]]:
    """One (start, end) window per day in [date_from, date_to], skipping
    weekends when ``working_days_only``. Overnight windows roll end to +1 day."""
    d0 = datetime.strptime(date_from, "%Y-%m-%d").date()
    d1 = datetime.strptime(date_to, "%Y-%m-%d").date()
    if d1 < d0:
        d1 = d0
    sh, sm = _parse_hhmm(time_from, (0, 0))
    eh, em = _parse_hhmm(time_to, (23, 59))

    windows: list[tuple[datetime, datetime]] = []
    day = d0
    while day <= d1:
        if working_days_only and day.weekday() >= 5:  # Sat/Sun
            day += timedelta(days=1)
            continue
        start = datetime(day.year, day.month, day.day, sh, sm)
        end = datetime(day.year, day.month, day.day, eh, em)
        if end < start:  # overnight window
            end += timedelta(days=1)
        windows.append((start, end))
        day += timedelta(days=1)
    return windows


def _parse_hhmm(value: str | None, default: tuple[int, int]) -> tuple[int, int]:
    if not value:
        return default
    hh, _, mm = value.partition(":")
    return int(hh), int(mm)
