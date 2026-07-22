"""Street-level geocoding of outage announcements via Nominatim (OSM).

Announcements name concrete streets ("УЛ. ХАН АСПАРУХ; УЛ. ЕДЕЛВАЙС…"), but the
gazetteer only knows settlement centroids, so the map paints the whole town.
This module extracts street names from the announced ``area_text`` and geocodes
each against Nominatim so the map can draw small per-street zones instead.

Findings that shaped the implementation (probed 2026-07-13):
- the "ул./бул." prefix must be stripped or Nominatim finds nothing;
- free-form queries are unsafe ("Еделвайс, Карлово" → a mountain peak), so we
  use a *structured* query (street=/city=/country=) and accept only
  ``class == "highway"`` results;
- OSM has essentially no named ТП (transformer stations) — those stay on the
  settlement-circle fallback.

Nominatim usage policy: results are cached in SQLite forever (street locations
are stable; negative results are cached too), and real HTTP calls are throttled
to >= 1 call/second. All geocoding happens in the background scrape job, never
in a request handler.
"""

import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request

from sqlalchemy.orm import Session

from .models import GeocodeCache
from .normalize import normalize_text

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "spira-li/0.1 (planned outage checker; street geocoding)"
MAX_STREETS_PER_OUTAGE = 15
MIN_SECONDS_BETWEEN_CALLS = 1.1
# Prefix so settlement cache keys never collide with street keys ('city|street').
_SETTLEMENT_KEY = "#settlement#"

# "ул. Хан Аспарух", 'бул. „Освобождение"', 'ул. "Крали Марко"' — the name runs
# until a separator (;,.), a quote, the word "до", or a house-number marker
# (№/N/бл.). ВиК notices quote street names heavily, so a closing quote must end
# the name.
_STREET_RE = re.compile(
    r"\b(?:ул|бул|пл)\.\s*[„\"'“]?([А-Яа-я0-9][А-Яа-я0-9\s\-]*?)"
    r"(?=\s*(?:№|N\b|бл\.|до\b|[;,.„\"'“”]|$))",
    re.IGNORECASE,
)

_throttle_lock = threading.Lock()
_last_call = 0.0


# A trailing house-number token: a number (opt. № and letter suffix like 51Б),
# a lone entrance letter (Б/В), or the joiners и/до. Digits are allowed inside
# street names ("12 Април"), so only a *trailing* run that contains a number is
# stripped — bare house numbers otherwise break geocoding.
_HOUSE_TOKEN = re.compile(r"^(?:№?\d+[А-Яа-я]?|[А-Яа-я]|и|до)$", re.IGNORECASE)


def _strip_house_numbers(name: str) -> str:
    tokens = name.split()
    i = len(tokens)
    saw_number = False
    while i > 0 and _HOUSE_TOKEN.match(tokens[i - 1]):
        if re.match(r"^№?\d", tokens[i - 1]):
            saw_number = True
        i -= 1
    # Only strip when the trailing run is actually house numbers, and never
    # strip the whole name away.
    if saw_number and i > 0:
        return " ".join(tokens[:i])
    return name


def extract_streets(area_text: str) -> list[str]:
    """Street names from the announced address text, deduped, title-cased,
    capped at MAX_STREETS_PER_OUTAGE."""
    streets: list[str] = []
    seen: set[str] = set()
    for m in _STREET_RE.finditer(area_text or ""):
        name = " ".join(w.capitalize() for w in m.group(1).split())
        name = _strip_house_numbers(name)
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        streets.append(name)
        if len(streets) >= MAX_STREETS_PER_OUTAGE:
            break
    return streets


def geocode_street(db: Session, street: str, city: str) -> tuple[float, float] | None:
    """Cached lookup of a street's location within a settlement.

    Cache stores negative results too; transient HTTP failures are NOT cached
    so they get retried on the next scrape."""
    key = f"{normalize_text(city)}|{normalize_text(street)}"
    hit = db.get(GeocodeCache, key)
    if hit is not None:
        return (hit.lat, hit.lng) if hit.found else None

    try:
        _throttle()
        result = _nominatim_lookup(street, _bare_city(city))
    except Exception:
        logger.warning("geocode failed for %s / %s", street, city, exc_info=True)
        return None

    db.add(
        GeocodeCache(
            key=key,
            found=result is not None,
            lat=result[0] if result else None,
            lng=result[1] if result else None,
        )
    )
    db.commit()
    return result


def outage_points(db: Session, area_text: str, city: str) -> list[tuple[float, float]]:
    """All geocodable street points for one announcement."""
    points = []
    for street in extract_streets(area_text):
        p = geocode_street(db, street, city)
        if p is not None:
            points.append(p)
    return points


def geocode_settlement(db: Session, city: str) -> tuple[float, float] | None:
    """Cached lookup of a settlement's centroid (village/town). Used as the
    fallback when an announcement names no geocodable streets (e.g. a ТП in a
    village)."""
    key = f"{_SETTLEMENT_KEY}|{normalize_text(city)}"
    hit = db.get(GeocodeCache, key)
    if hit is not None:
        return (hit.lat, hit.lng) if hit.found else None

    try:
        _throttle()
        result = _nominatim_settlement(_bare_city(city))
    except Exception:
        logger.warning("settlement geocode failed for %s", city, exc_info=True)
        return None

    db.add(
        GeocodeCache(
            key=key,
            found=result is not None,
            lat=result[0] if result else None,
            lng=result[1] if result else None,
        )
    )
    db.commit()
    return result


def resolve_outage_geo(
    db: Session, area_text: str, city: str
) -> tuple[list[tuple[float, float]], str | None]:
    """Best geometry for an announcement: geocoded streets if any, else the
    settlement centroid, else nothing. Returns (points, kind)."""
    streets = outage_points(db, area_text, city)
    if streets:
        return streets, "streets"
    settlement = geocode_settlement(db, city)
    if settlement is not None:
        return [settlement], "settlement"
    return [], None


def backfill_geocodes(db: Session) -> int:
    """Geocode every current/future outage that hasn't been tried yet.

    Runs inside the background scrape job (slow path is fine there). Stores
    '[]' for announcements with no geocodable streets so they aren't retried
    every cycle; new records arrive with NULL and get picked up here."""
    from sqlalchemy import select

    from .models import PlannedOutage

    from datetime import datetime

    rows = db.scalars(
        select(PlannedOutage).where(
            PlannedOutage.end_time >= datetime.now(),
            PlannedOutage.geo_points.is_(None),
        )
    ).all()
    for o in rows:
        points, kind = resolve_outage_geo(db, o.area_text, o.city)
        o.geo_points = json.dumps(points)
        o.geo_kind = kind
    db.commit()
    return len(rows)


def _bare_city(city: str) -> str:
    """'гр. Карлово' / 'с. Ягодово' -> 'Карлово' / 'Ягодово'."""
    return re.sub(r"^\s*(?:гр|с)\.\s*", "", city or "").strip()


def _throttle() -> None:
    """Enforce Nominatim's 1 req/s policy across threads (cache hits skip)."""
    global _last_call
    with _throttle_lock:
        wait = _last_call + MIN_SECONDS_BETWEEN_CALLS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()


def _nominatim_lookup(street: str, city: str) -> tuple[float, float] | None:
    """Structured Nominatim search; only highway results count (a free-form
    match may be a peak, a shop, anything)."""
    params = urllib.parse.urlencode(
        {
            "street": street,
            "city": city,
            "country": "България",
            "format": "json",
            "limit": 3,
        }
    )
    req = urllib.request.Request(
        f"{NOMINATIM_URL}?{params}", headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        results = json.loads(resp.read().decode("utf-8"))
    for r in results:
        if r.get("class") == "highway":
            return float(r["lat"]), float(r["lon"])
    return None


# Small settlements where an outage/ТП realistically covers ~the whole place, so
# an 800 m circle is honest. Large cities are excluded — an 800 m circle at a
# city centroid implies precision we don't have; those fall to the wide
# gazetteer circle instead.
_SETTLEMENT_TYPES = {"village", "hamlet", "town", "isolated_dwelling", "suburb"}


def _nominatim_settlement(city: str) -> tuple[float, float] | None:
    """Structured settlement search; accepts only small 'place' settlements
    (village/town/…), never a city or a random POI sharing the name."""
    params = urllib.parse.urlencode(
        {
            "city": city,
            "country": "България",
            "featuretype": "settlement",
            "format": "json",
            "addressdetails": 0,
            "limit": 3,
        }
    )
    req = urllib.request.Request(
        f"{NOMINATIM_URL}?{params}", headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        results = json.loads(resp.read().decode("utf-8"))
    for r in results:
        if r.get("class") == "place" and r.get("type") in _SETTLEMENT_TYPES:
            return float(r["lat"]), float(r["lon"])
    return None
