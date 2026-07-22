"""Tests for street extraction + cached Nominatim geocoding.

HTTP calls are always monkeypatched; the throttle is asserted indirectly
(cache hits must not invoke HTTP at all).
"""

import pytest

from app import geocode
from app.geocode import (
    extract_streets,
    geocode_settlement,
    geocode_street,
    resolve_outage_geo,
)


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
    # Distinct names (a trailing number would be treated as a house number and
    # collapse them). Include a duplicate to exercise dedup.
    names = [f"ул. Уличка{chr(1072 + i)}" for i in range(30)]
    text = "; ".join(names) + "; " + names[0]
    streets = extract_streets(text)
    assert len(streets) == geocode.MAX_STREETS_PER_OUTAGE
    assert len(set(streets)) == len(streets)


def test_extract_returns_empty_when_no_street_tokens():
    assert extract_streets("ТП 5 Ягодово, източна част на селото") == []


def test_extract_handles_quoted_names_and_ranges():
    # ВиК notices quote street names and use "ул. X до ул. Y" ranges.
    text = 'ул. "Авксентий Велешки" до ул."Крали Марко"'
    assert extract_streets(text) == ["Авксентий Велешки", "Крали Марко"]


def test_extract_strips_trailing_house_numbers():
    # Bare house numbers (no №) polluted the name and broke geocoding
    # ("Георги Бенковски 51 И 53" -> Nominatim miss -> whole-city blob).
    assert extract_streets("ул. Георги Бенковски 51 и 53") == ["Георги Бенковски"]
    assert extract_streets("ул. Георги Бенковски 27 Б и В") == ["Георги Бенковски"]
    assert extract_streets("ул. Хан Кубрат 1") == ["Хан Кубрат"]
    # multiple house-number variants of one street collapse to a single point
    assert extract_streets(
        "ул. Георги Бенковски 51 и 53; ул. Георги Бенковски 27 Б и В"
    ) == ["Георги Бенковски"]


def test_extract_keeps_numbers_that_belong_to_the_name():
    # A number that is part of the street name (leading) must be kept.
    assert extract_streets("ул. 12 Април") == ["12 Април"]
    assert extract_streets("ул. 6-ти Септември") == ["6-ти Септември"]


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


# --- settlement geocoding ----------------------------------------------------

def test_geocode_settlement_caches(db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        geocode, "_nominatim_settlement", lambda city: calls.append(city) or (42.1, 24.7)
    )
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    assert geocode_settlement(db, "с. Ягодово") == (42.1, 24.7)
    assert geocode_settlement(db, "с. Ягодово") == (42.1, 24.7)  # cache hit
    assert len(calls) == 1


def test_geocode_settlement_negative_cached(db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        geocode, "_nominatim_settlement", lambda city: calls.append(1) or None
    )
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    assert geocode_settlement(db, "с. Няма") is None
    assert geocode_settlement(db, "с. Няма") is None
    assert len(calls) == 1


def test_settlement_and_street_caches_do_not_collide(db, monkeypatch):
    monkeypatch.setattr(geocode, "_nominatim_lookup", lambda s, c: (1.0, 1.0))
    monkeypatch.setattr(geocode, "_nominatim_settlement", lambda c: (2.0, 2.0))
    monkeypatch.setattr(geocode, "_throttle", lambda: None)
    # same textual key "ягодово" as street vs settlement must not clash
    assert geocode_street(db, "Ягодово", "с. Ягодово") == (1.0, 1.0)
    assert geocode_settlement(db, "с. Ягодово") == (2.0, 2.0)


def test_nominatim_settlement_rejects_city_accepts_village(monkeypatch):
    import io
    import json as _json
    from app import geocode as g

    class _Resp:
        def __init__(self, payload):
            self._b = _json.dumps(payload).encode()
        def read(self):
            return self._b
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    # A city result must be rejected (too big for an 800 m circle).
    monkeypatch.setattr(
        g.urllib.request, "urlopen",
        lambda req, timeout=15: _Resp([{"class": "place", "type": "city",
                                        "lat": "42.14", "lon": "24.75"}]),
    )
    assert g._nominatim_settlement("Пловдив") is None

    # A village result is accepted.
    monkeypatch.setattr(
        g.urllib.request, "urlopen",
        lambda req, timeout=15: _Resp([{"class": "place", "type": "village",
                                        "lat": "42.11", "lon": "24.85"}]),
    )
    assert g._nominatim_settlement("Ягодово") == (42.11, 24.85)


# --- resolve_outage_geo (streets win, else settlement, else empty) ----------

def test_resolve_prefers_streets(db, monkeypatch):
    monkeypatch.setattr(geocode, "_nominatim_lookup", lambda s, c: (42.6, 24.8))
    monkeypatch.setattr(geocode, "_nominatim_settlement", lambda c: (0.0, 0.0))
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    points, kind = resolve_outage_geo(db, "УЛ. ХАН АСПАРУХ", "гр. Карлово")
    assert kind == "streets"
    assert points == [(42.6, 24.8)]


def test_resolve_falls_back_to_settlement(db, monkeypatch):
    monkeypatch.setattr(geocode, "_nominatim_lookup", lambda s, c: None)
    monkeypatch.setattr(geocode, "_nominatim_settlement", lambda c: (42.11, 24.7))
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    points, kind = resolve_outage_geo(db, "ТП 5 Ягодово", "с. Ягодово")
    assert kind == "settlement"
    assert points == [(42.11, 24.7)]


def test_resolve_empty_when_nothing_found(db, monkeypatch):
    monkeypatch.setattr(geocode, "_nominatim_lookup", lambda s, c: None)
    monkeypatch.setattr(geocode, "_nominatim_settlement", lambda c: None)
    monkeypatch.setattr(geocode, "_throttle", lambda: None)

    points, kind = resolve_outage_geo(db, "ТП без село", "неизвестно")
    assert points == []
    assert kind is None
