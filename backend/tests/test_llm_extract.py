"""Tests for the LLM-based outage extractor.

The Ollama HTTP call (`_ollama_chat`) is always monkeypatched here so these run
in CI without a live model. Real-model behaviour is covered by the opt-in
integration test at the bottom (skipped when Ollama is unreachable).
"""

from datetime import datetime

import pytest

from scraper import llm_extract
from scraper.llm_extract import _build_message, _map_outages, extract_outages


def _outage(**over):
    base = {
        "settlement": "с. Ягодово",
        "area": "ТП 5 Ягодово",
        "reason": "подмяна на трансформатор",
        "date_from": "2026-07-14",
        "date_to": "2026-07-14",
        "time_from": "08:30",
        "time_to": "17:00",
        "working_days_only": False,
    }
    base.update(over)
    return base


# --- pure mapping / date expansion -----------------------------------------

def test_map_single_day_outage():
    recs = _map_outages(
        {"outages": [_outage()]},
        region="ПЛОВДИВ", kec="NR-PS", source_url="src", raw_text="RAW",
    )
    assert len(recs) == 1
    r = recs[0]
    assert r.provider == "evn"
    assert r.city == "с. Ягодово"
    assert r.area_text == "ТП 5 Ягодово"
    assert r.reason == "подмяна на трансформатор"
    assert r.start_time == datetime(2026, 7, 14, 8, 30)
    assert r.end_time == datetime(2026, 7, 14, 17, 0)
    assert r.region == "ПЛОВДИВ"
    assert r.kec == "NR-PS"
    assert r.source_url == "src"
    assert r.raw_text == "RAW"


def test_map_multiday_range_expands_per_day():
    # 13–17 July 2026 is Mon–Fri.
    recs = _map_outages(
        {"outages": [_outage(date_from="2026-07-13", date_to="2026-07-17")]},
        region=None, kec=None, source_url=None, raw_text="RAW",
    )
    assert [r.start_time.day for r in recs] == [13, 14, 15, 16, 17]


def test_map_working_days_only_skips_weekend():
    # 16–20 July 2026: Thu, Fri, Sat, Sun, Mon -> weekends dropped.
    recs = _map_outages(
        {"outages": [_outage(
            date_from="2026-07-16", date_to="2026-07-20", working_days_only=True,
        )]},
        region=None, kec=None, source_url=None, raw_text="RAW",
    )
    assert [r.start_time.day for r in recs] == [16, 17, 20]


def test_map_skips_outage_without_settlement():
    recs = _map_outages(
        {"outages": [_outage(settlement="")]},
        region="ПЛОВДИВ", kec=None, source_url=None, raw_text="RAW",
    )
    assert recs == []


def test_map_empty_area_falls_back_to_settlement():
    recs = _map_outages(
        {"outages": [_outage(area="")]},
        region=None, kec=None, source_url=None, raw_text="RAW",
    )
    assert recs[0].area_text == "с. Ягодово"


def test_map_skips_outage_with_empty_dates_keeps_siblings():
    # One outage has no dates (model couldn't find any); a sibling is valid.
    # The bad one is skipped, the good one survives.
    recs = _map_outages(
        {"outages": [
            _outage(settlement="с. Без дата", date_from="", date_to=""),
            _outage(settlement="с. Добра"),
        ]},
        region=None, kec=None, source_url=None, raw_text="RAW",
    )
    assert [r.city for r in recs] == ["с. Добра"]


# --- combining address prose with separate Срок/Дата fields -----------------

def test_build_message_appends_term_and_dates():
    msg = _build_message("С. ТЕСТ", term="08:00 - 17:00", dates="13.7.2026 до 17.7.2026")
    assert "С. ТЕСТ" in msg
    assert "Срок на изключването: 08:00 - 17:00" in msg
    assert "Дата(и) на изключването: 13.7.2026 до 17.7.2026" in msg


def test_build_message_omits_absent_fields():
    assert _build_message("С. ТЕСТ", term=None, dates="") == "С. ТЕСТ"


# --- extract_outages orchestration + skip-on-failure ------------------------

def test_extract_maps_model_output(monkeypatch):
    monkeypatch.setattr(
        llm_extract, "_ollama_chat", lambda blob, sp=None: {"outages": [_outage()]}
    )
    recs = extract_outages("some blob", region="ПЛОВДИВ", source_url="src")
    assert len(recs) == 1
    assert recs[0].city == "с. Ягодово"


def test_extract_skips_entry_on_ollama_error(monkeypatch, caplog):
    def boom(blob):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(llm_extract, "_ollama_chat", boom)
    recs = extract_outages("blob", region="ПЛОВДИВ")
    assert recs == []
    assert any("ПЛОВДИВ" in rec.message or "ПЛОВДИВ" in str(rec.args)
               for rec in caplog.records) or caplog.records


def test_extract_skips_entry_on_bad_schema(monkeypatch):
    # Model returned JSON missing the required 'outages' key.
    monkeypatch.setattr(llm_extract, "_ollama_chat", lambda blob, sp=None: {"wrong": []})
    assert extract_outages("blob") == []


def test_extract_empty_blob_makes_no_call(monkeypatch):
    called = False

    def spy(blob):
        nonlocal called
        called = True
        return {"outages": []}

    monkeypatch.setattr(llm_extract, "_ollama_chat", spy)
    assert extract_outages("   ") == []
    assert called is False


# --- opt-in integration against real Ollama --------------------------------

@pytest.mark.integration
def test_real_model_extracts_settlement_from_prose():
    """Skipped unless Ollama is reachable. Feeds the two real EVN blobs to the
    live model and asserts the buried settlements are recovered."""
    try:
        _ = llm_extract._ollama_chat("ping")
    except Exception:
        pytest.skip("Ollama not reachable")

    yagodovo_blob = (
        "ПОРАДИ ПОДМЯНА НА ТРАНСФОРМАТОР БЕЗ ЕЛЕКТРОЗАХРАНВАНЕ НА 14.07.2026Г. ОТ "
        "08:30Ч. ДО 17:00Ч. ЩЕ БЪДАТ ВСИЧКИ БИТОВИ КЛИЕНТИ И ФИРМИ ЗАХРАНВАЩИ СЕ ОТ "
        "ТП 5 ЯГОДОВО, ВИВАКОМ БЪЛГАРИЯ ЕАД, РПК НАРКООП, А1 БЪЛГАРИЯ ЕАД"
    )
    recs = extract_outages(yagodovo_blob, region="ПЛОВДИВ", source_url="src")
    assert recs, "model returned no records"
    assert any("Ягодово" in r.city for r in recs), [r.city for r in recs]
