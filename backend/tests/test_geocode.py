"""Tests for street extraction + cached Nominatim geocoding.

HTTP calls are always monkeypatched; the throttle is asserted indirectly
(cache hits must not invoke HTTP at all).
"""

import pytest

from app import geocode
from app.geocode import extract_streets, geocode_street


# --- street extraction -------------------------------------------------------

def test_extracts_streets_from_real_karlovo_text():
    text = (
        "БУЛ. ОСВОБОЖДЕНИЕ № 36, 38, 42, 55, 57, 59, 61, 63 И 65; "
        "УЛ. ХАН АСПАРУХ; УЛ. ЕДЕЛВАЙС; УЛ. 12 АПРИЛ; УЛ. ГЕНЕРАЛ КАРЦОВ"
    )
    streets = extract_streets(text)
    assert streets == [
        "Освобождение",
        "Хан Аспарух",
        "Еделвайс",
        "12 Април",
        "Генерал Карцов",
    ]


def test_extract_dedupes_and_caps():
    text = "; ".join(f"ул. Улица {i}" for i in range(30)) + "; ул. Улица 1"
    streets = extract_streets(text)
    assert len(streets) == geocode.MAX_STREETS_PER_OUTAGE
    assert len(set(streets)) == len(streets)


def test_extract_returns_empty_when_no_street_tokens():
    assert extract_streets("ТП 5 Ягодово, източна част на селото") == []


# --- geocoding with cache ----------------------------------------------------

@pytest.fixture()
def db():
    from app.db import SessionLocal, init_db
    from app.models import GeocodeCache

    init_db()
    s = SessionLocal()
    # The in-memory DB is shared across tests — start with a clean cache.
    s.query(GeocodeCache).delete()
    s.commit()
    yield s
    s.close()


def test_geocode_miss_calls_http_then_caches(db, monkeypatch):
    calls = []

    def fake_http(street, city):
        calls.append((street, city))
        return (42.64, 24.81)

    monkeypatch.setattr(geocode, "_nominatim_lookup", fake_http)
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    p1 = geocode_street(db, "Хан Аспарух", "гр. Карлово")
    p2 = geocode_street(db, "Хан Аспарух", "гр. Карлово")  # cache hit

    assert p1 == (42.64, 24.81)
    assert p2 == (42.64, 24.81)
    assert len(calls) == 1  # second call served from cache


def test_geocode_negative_result_is_cached(db, monkeypatch):
    calls = []

    def fake_http(street, city):
        calls.append(1)
        return None

    monkeypatch.setattr(geocode, "_nominatim_lookup", fake_http)
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    assert geocode_street(db, "Несъществуваща", "гр. Карлово") is None
    assert geocode_street(db, "Несъществуваща", "гр. Карлово") is None
    assert len(calls) == 1


def test_geocode_http_error_returns_none_uncached(db, monkeypatch):
    calls = []

    def fake_http(street, city):
        calls.append(1)
        raise ConnectionError("nominatim down")

    monkeypatch.setattr(geocode, "_nominatim_lookup", fake_http)
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    assert geocode_street(db, "Еделвайс", "гр. Карлово") is None
    # Not cached as negative — retried next time.
    assert geocode_street(db, "Еделвайс", "гр. Карлово") is None
    assert len(calls) == 2


def test_outage_points_combines_extraction_and_geocoding(db, monkeypatch):
    monkeypatch.setattr(
        geocode, "_nominatim_lookup",
        lambda street, city: (42.0, 24.0) if street == "Хан Аспарух" else None,
    )
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    pts = geocode.outage_points(db, "УЛ. ХАН АСПАРУХ; УЛ. НЕПОЗНАТА", "гр. Карлово")
    assert pts == [(42.0, 24.0)]
