from datetime import datetime, timedelta

from app.matching import area_matches, city_matches, find_planned_outage
from app.models import PlannedOutage

AREA = "кв. Тракия, ул. „Съединение“ №1-15, бл. 140-146"


def test_area_matches_quarter_with_and_without_prefix():
    assert area_matches("Тракия", AREA)
    assert area_matches("кв. Тракия", AREA)
    # user says "ж.к.", announcement says "кв." — core name still matches
    assert area_matches("ж.к. Тракия", AREA)
    assert area_matches("ул. Съединение", AREA)
    assert area_matches("Съединение", AREA)


def test_area_does_not_match_other_street():
    assert not area_matches("ул. Иван Вазов", AREA)
    assert not area_matches("", AREA)


def test_city_matches_variants():
    assert city_matches("Пловдив", "гр. Пловдив")
    assert city_matches("гр. Пловдив", "Пловдив")
    assert not city_matches("Асеновград", "гр. Пловдив")


def _outage(db, city, area_text, start, end):
    o = PlannedOutage(
        provider="evn", city=city, area_text=area_text,
        start_time=start, end_time=end, reason=None, source_url=None,
    )
    db.add(o)
    db.commit()
    return o


def test_find_planned_outage(client):
    from app.db import SessionLocal

    now = datetime.now()
    db = SessionLocal()
    try:
        past = _outage(db, "гр. Пловдив", AREA, now - timedelta(days=2), now - timedelta(days=2, hours=-4))
        upcoming = _outage(db, "гр. Пловдив", AREA, now + timedelta(days=1), now + timedelta(days=1, hours=6))

        found = find_planned_outage(db, "Пловдив", "Тракия", now)
        assert found is not None and found.id == upcoming.id

        assert find_planned_outage(db, "Пловдив", "Кючук Париж", now) is None
        assert find_planned_outage(db, "Варна", "Тракия", now) is None
        # city-only check matches any outage in the city
        assert find_planned_outage(db, "Пловдив", None, now).id == upcoming.id
        assert past.id != upcoming.id
    finally:
        db.close()
