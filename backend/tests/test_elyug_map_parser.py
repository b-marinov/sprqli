from datetime import date, datetime
from pathlib import Path

from scraper.elyug_map import fetch_map_outages, parse_map_outages
from scraper.evn import parse_planned_outages

FIX = Path(__file__).parent / "fixtures"
MAP_TXT = FIX / "elyug_map.txt"
MAP_HTML = FIX / "elyug_map.html"
# Real page captured from abschaltung4.asp (Пловдив region), windows-1251 with
# HTML-entity labels for Срок/Дата — the exact shape the scraper sees live.
REAL = FIX / "elyug_abschaltung_plovdiv.html"


# --- Real elyug page --------------------------------------------------------

def test_real_page_topolovo_range_working_days():
    records = parse_map_outages(REAL.read_text(encoding="utf-8"), source_url="src")
    topolovo = [r for r in records if r.city == "с. Тополово"]
    # 13–17 July 2026 is Mon–Fri: five working-day records.
    assert len(topolovo) == 5
    first = topolovo[0]
    assert first.provider == "evn"
    assert first.region == "ПЛОВДИВ"
    assert first.kec == "NR-PS Пловдив-Aсеновград"  # label decoded from entities
    assert first.start_time == datetime(2026, 7, 13, 8, 0)
    assert first.end_time == datetime(2026, 7, 13, 17, 0)
    assert topolovo[-1].start_time == datetime(2026, 7, 17, 8, 0)
    assert "кастрене" in first.reason.lower()


def test_real_page_place_without_prefix_is_not_dropped():
    # "…ЗАХРАНВАЩИ СЕ ОТ ТП 5 ЯГОДОВО…" has no гр./с. token; the entry must still
    # be kept, with city falling back to the province.
    records = parse_map_outages(REAL.read_text(encoding="utf-8"))
    yagodovo = [r for r in records if "ЯГОДОВО" in r.area_text]
    assert yagodovo, "entry without a с./гр. settlement must not be dropped"
    assert yagodovo[0].city == "Пловдив"  # province fallback
    assert yagodovo[0].start_time == datetime(2026, 7, 14, 8, 30)
    assert "ВИВАКОМ" in yagodovo[0].area_text  # full firm/street list retained


def test_real_page_street_list_retained_and_settlement_trimmed():
    records = parse_map_outages(REAL.read_text(encoding="utf-8"))
    stryama = [r for r in records if "ОКОЛОВРЪСТНА" in r.area_text]
    assert stryama
    assert stryama[0].city == "с. Стряма"  # trailing "УЛ" trimmed off the name
    assert "ТЕРВЕЛ" in stryama[0].area_text  # whole street list kept for matching


def test_real_page_settlement_variants():
    records = parse_map_outages(REAL.read_text(encoding="utf-8"))
    by_marker = lambda needle: next(r for r in records if needle in r.area_text)
    # trailing "с. Name"
    assert by_marker("ТП-1 Кръстевич").city == "с. Кръстевич"
    # two-word village name
    assert by_marker("Детска градина").city == "с. Старо Железаре"
    # single-day range (same date twice) yields exactly one day
    kr = by_marker("ТП-1 Кръстевич")
    assert kr.start_time.date() == date(2026, 7, 13)


def test_real_page_nothing_dropped():
    records = parse_map_outages(REAL.read_text(encoding="utf-8"))
    # The fixture has 8 announcement blocks; only Тополово expands (to 5), the
    # rest are single-day -> 7 + 5 = 12 records, and every block is represented.
    assert len(records) == 12


# --- Live scraper (9 region pages, windows-1251) ----------------------------

def test_fetch_map_outages_loops_nine_regions(monkeypatch):
    raw = REAL.read_text(encoding="utf-8")
    content = raw.encode("windows-1251", errors="replace")  # what the site returns
    calls: list[str] = []

    class _Resp:
        def __init__(self):
            self.content = content

        def raise_for_status(self):
            pass

    class _Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, timeout=30):
            calls.append(url)
            return _Resp()

    monkeypatch.setattr("scraper.elyug_map.requests.Session", lambda: _Session())
    records = fetch_map_outages("https://example.test/abschaltung_bg/")

    assert len(calls) == 9  # one GET per region page
    assert calls[0].endswith("abschaltung1.asp")
    assert calls[-1].endswith("abschaltung9.asp")
    # All 9 mock pages are identical -> deduped to a single page's worth.
    single = parse_map_outages(raw)
    assert len(records) == len(single)
    assert records[0].source_url.endswith("Planned_shutdowns.aspx")


# --- Manual-ingestion text path + dispatcher (synthetic fixtures) -----------

def test_parses_topolovo_from_pasted_text():
    records = parse_map_outages(MAP_TXT.read_text(encoding="utf-8"), source_url="fixture")
    topolovo = [r for r in records if r.city == "с. Тополово"]
    assert len(topolovo) == 5
    assert topolovo[0].start_time == datetime(2026, 7, 13, 8, 0)
    assert "ТОПОЛОВО" in topolovo[0].area_text


def test_weekend_days_skipped_and_time_fallback_from_address():
    records = parse_map_outages(MAP_TXT.read_text(encoding="utf-8"))
    markovo = [r for r in records if r.city == "с. Марково"]
    # 16–20 July 2026, working days only -> Thu 16, Fri 17, Mon 20 (Sat/Sun out).
    assert [r.start_time.day for r in markovo] == [16, 17, 20]
    assert markovo[0].start_time == datetime(2026, 7, 16, 9, 0)
    assert markovo[0].end_time == datetime(2026, 7, 16, 15, 0)


def test_html_single_date_entry():
    records = parse_map_outages(MAP_HTML.read_text(encoding="utf-8"))
    assert len(records) == 1
    assert records[0].city == "гр. Асеновград"
    assert records[0].region == "ПЛОВДИВ"
    assert records[0].start_time == datetime(2026, 7, 14, 10, 0)


def test_dispatcher_falls_back_to_map_parser():
    records = parse_planned_outages(MAP_HTML.read_text(encoding="utf-8"))
    assert any(r.city == "гр. Асеновград" for r in records)


def test_no_entries_returns_empty():
    assert parse_map_outages("<html><body><p>Няма изключвания.</p></body></html>") == []
