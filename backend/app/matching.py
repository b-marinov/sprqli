"""Matching a user's (city, area) against announced planned outages.

MVP strategy per the plan: plain text containment over normalized strings.
No geocoding — an announcement's `area_text` is free text, so we check
whether the user's street/quarter (with abbreviations expanded and type
words stripped) occurs in it.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import PlannedOutage
from .normalize import normalize_text, strip_type_words


def city_matches(user_city: str, outage_city: str) -> bool:
    a = strip_type_words(normalize_text(user_city))
    b = strip_type_words(normalize_text(outage_city))
    if not a or not b:
        return False
    return a == b or a in b or b in a


def area_matches(user_area: str, area_text: str) -> bool:
    query = normalize_text(user_area)
    text = normalize_text(area_text)
    if not query or not text:
        return False
    if query in text:
        return True
    core = strip_type_words(query)
    return bool(core) and core in text


def find_planned_outage(
    db: Session, city: str, area: str | None, now: datetime
) -> PlannedOutage | None:
    """Return the soonest announced outage still relevant (not yet ended)
    that matches the user's city and, when given, street/quarter."""
    candidates = db.scalars(
        select(PlannedOutage)
        .where(PlannedOutage.end_time >= now)
        .order_by(PlannedOutage.start_time)
    ).all()
    for outage in candidates:
        if not city_matches(city, outage.city):
            continue
        if area and not area_matches(area, outage.area_text):
            continue
        return outage
    return None
