from datetime import datetime
from pathlib import Path

from scraper.elyug_map import fetch_map_outages, parse_map_outages
from scraper.evn import parse_planned_outages

FIX = Path(__file__).parent / "fixtures"
MAP_TXT = FIX / "elyug_map.txt"
MAP_HTML = FIX / "elyug_map.html"


def test_parses_topolovo_range_working_days():
    records = parse_map_outages(MAP_TXT.read_text(encoding="utf-8"), source_url="fixture")
    topolovo = [r for r in records if r.city == "с. Тополово"]
    # 13–17 July 2026 is Mon–Fri: five working days.
    assert len(topolovo) == 5
    first = topolovo[0]
    assert first.provider == "evn"
    assert first.region == "ПЛОВДИВ"
    assert first.kec == "NR-PS Пловдив-Aсеновград"
    assert first.start_time == datetime(2026, 7, 13, 8, 0)
    assert first.end_time == datetime(2026, 7, 13, 17, 0)
    assert topolovo[-1].start_time == datetime(2026, 7, 17, 8, 0)
    assert "кастрене" in first.reason.lower()
    assert "ТОПОЛОВО" in first.area_text
    assert first.source_url == "fixture"


def test_weekend_days_skipped_and_time_fallback_from_address():
    records = parse_map_outages(MAP_TXT.read_text(encoding="utf-8"))
    markovo = [r for r in records if r.city == "с. Марково"]
    # 16–20 July 2026, working days only -> Thu 16, Fri 17, Mon 20 (Sat/Sun out).
    assert [r.start_time.day for r in markovo] == [16, 17, 20]
    # The "Срок" field is absent for this entry, so times come from the address.
    assert markovo[0].start_time == datetime(2026, 7, 16, 9, 0)
    assert markovo[0].end_time == datetime(2026, 7, 16, 15, 0)


def test_html_single_date_entry():
    records = parse_map_outages(MAP_HTML.read_text(encoding="utf-8"))
    assert len(records) == 1
    r = records[0]
    assert r.city == "гр. Асеновград"
    assert r.region == "ПЛОВДИВ"
    assert r.start_time == datetime(2026, 7, 14, 10, 0)
    assert r.end_time == datetime(2026, 7, 14, 14, 0)


def test_dispatcher_falls_back_to_map_parser():
    # The sentence parser matches nothing in the label format; the dispatcher
    # must fall back to the map parser.
    records = parse_planned_outages(MAP_HTML.read_text(encoding="utf-8"))
    assert any(r.city == "гр. Асеновград" for r in records)


def test_no_entries_returns_empty():
    assert parse_map_outages("<html><body><p>Няма изключвания.</p></body></html>") == []


def test_fetch_map_outages_get_path(monkeypatch):
    html = MAP_HTML.read_text(encoding="utf-8")

    class _Resp:
        text = html

        def raise_for_status(self):
            pass

    class _Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, timeout=30):
            return _Resp()

        def post(self, *args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("postback must not run when GET yields records")

    monkeypatch.setattr("scraper.elyug_map.requests.Session", lambda: _Session())
    records = fetch_map_outages("https://example.test/planned")
    assert len(records) == 1
    assert records[0].city == "гр. Асеновград"
    assert records[0].source_url == "https://example.test/planned"
