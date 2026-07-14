"""store_records identity: the same source announcement must not duplicate
across scrape cycles even when the LLM transcribes area_text differently."""

from datetime import datetime

from app.db import SessionLocal, init_db
from app.models import PlannedOutage
from app.storage import store_records
from scraper.base import PlannedOutageRecord


def _rec(area_text, raw_text, city="гр. Садово", start=datetime(2026, 7, 17, 8, 30)):
    return PlannedOutageRecord(
        provider="evn",
        city=city,
        area_text=area_text,
        start_time=start,
        end_time=datetime(2026, 7, 17, 17, 0),
        reason=None,
        source_url="src",
        raw_text=raw_text,
        region="ПЛОВДИВ",
        kec="NR-PS",
    )


def _fresh_db():
    init_db()
    db = SessionLocal()
    db.query(PlannedOutage).delete()
    db.commit()
    return db


def test_same_source_different_area_text_is_not_duplicated():
    """Two scrapes of the same announcement whose LLM output differs only in
    the transcribed area_text ('тъкачни' vs 'Теканни') must collapse to one."""
    db = _fresh_db()
    blob = "ИНСТИТУТ ТЪКАЧНИ КУЛТУРИ"  # the stable source text
    added1 = store_records(db, [_rec("Институт тъкачни култури", blob)])
    added2 = store_records(db, [_rec("Институт Теканни култури", blob)])
    assert added1 == 1
    assert added2 == 0
    assert db.query(PlannedOutage).count() == 1


def test_different_source_same_city_and_time_are_kept():
    """Genuinely different announcements (different source text) in the same
    city at the same time must both survive."""
    db = _fresh_db()
    added1 = store_records(db, [_rec("ТП Водоема", "ТП ВОДОЕМА ТЕЦ")])
    added2 = store_records(db, [_rec("ТП Батмиш", "ТП БАТМИШ")])
    assert added1 == 1
    assert added2 == 1
    assert db.query(PlannedOutage).count() == 2


def test_reingesting_identical_records_adds_nothing():
    db = _fresh_db()
    recs = [_rec("Институт тъкачни култури", "ИНСТИТУТ ТЪКАЧНИ КУЛТУРИ")]
    assert store_records(db, recs) == 1
    assert store_records(db, recs) == 0
    assert db.query(PlannedOutage).count() == 1


def test_utility_is_persisted_and_water_coexists_with_power():
    db = _fresh_db()
    power = _rec("ул. Тест", "УЛ ТЕСТ")  # utility defaults to 'power'
    water = PlannedOutageRecord(
        provider="vik_plovdiv", city="гр. Садово", area_text="ул. Тест",
        start_time=datetime(2026, 7, 17, 8, 30),
        end_time=datetime(2026, 7, 17, 17, 0), reason=None,
        source_url="src", raw_text="УЛ ТЕСТ", utility="water",
    )
    assert store_records(db, [power]) == 1
    assert store_records(db, [water]) == 1  # same city/time, different provider
    rows = {r.provider: r.utility for r in db.query(PlannedOutage).all()}
    assert rows == {"evn": "power", "vik_plovdiv": "water"}


def test_missing_raw_text_falls_back_to_area_text_identity():
    """Legacy/sentence records without raw_text still dedupe on area_text."""
    db = _fresh_db()
    r = _rec("Институт тъкачни култури", None)
    assert store_records(db, [r]) == 1
    assert store_records(db, [r]) == 0
    assert db.query(PlannedOutage).count() == 1
