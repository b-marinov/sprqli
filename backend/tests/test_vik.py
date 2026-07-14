"""ViK (water) scraper: split the prose page into announcement blocks and
extract water outages via the shared LLM engine. Ollama is mocked here; a live
integration test is at the bottom (skipped when unreachable)."""

from pathlib import Path

import pytest

from scraper import vik
from scraper.vik import _split_announcements, fetch_water_outages

FIX = Path(__file__).parent / "fixtures"
VIK_HTML = FIX / "vik_maintenance.html"


def test_split_announcements_finds_each_notice():
    text = vik._to_text(VIK_HTML.read_text(encoding="utf-8"))
    blocks = _split_announcements(text)
    assert len(blocks) >= 5
    # every block is a self-contained notice with both the start and end time
    for b in blocks:
        assert b.startswith("на ")
        assert "водоподав" in b.lower()
        assert b.count(":") >= 2  # start and end HH:MM present


def test_fetch_water_outages_tags_provider_and_utility(monkeypatch):
    html = VIK_HTML.read_text(encoding="utf-8")

    class _Resp:
        text = html
        content = html.encode("utf-8")
        def raise_for_status(self):
            pass

    monkeypatch.setattr(vik.requests, "get", lambda *a, **k: _Resp())

    seen_calls = []

    def fake_extract(blob, **kw):
        seen_calls.append(kw)
        from scraper.base import PlannedOutageRecord
        from datetime import datetime
        return [PlannedOutageRecord(
            provider=kw["provider"], city="гр. Пловдив",
            area_text=blob[:20], start_time=datetime(2026, 7, 15, 9, 0),
            end_time=datetime(2026, 7, 15, 17, 0), reason=None,
            source_url=kw.get("source_url"), raw_text=blob,
            utility=kw["utility"],
        )]

    monkeypatch.setattr(vik, "extract_outages", fake_extract)
    records = fetch_water_outages("https://vik.test/maintenance/")

    assert records
    assert all(r.provider == "vik_plovdiv" for r in records)
    assert all(r.utility == "water" for r in records)
    # water-specific extraction params were passed through
    assert seen_calls[0]["default_city"] == "гр. Пловдив"


# --- default_city behaviour in the shared extractor -------------------------

def test_extractor_uses_default_city_when_llm_returns_none():
    from scraper import llm_extract
    data = {"outages": [{
        "settlement": "", "area": "ул. Рая", "reason": "ремонт",
        "date_from": "2026-07-15", "date_to": "2026-07-15",
        "time_from": "09:00", "time_to": "17:00", "working_days_only": False,
    }]}
    recs = llm_extract._map_outages(
        data, region=None, kec=None, source_url=None, raw_text="RAW",
        default_city="гр. Пловдив", provider="vik_plovdiv", utility="water",
    )
    assert len(recs) == 1
    assert recs[0].city == "гр. Пловдив"
    assert recs[0].provider == "vik_plovdiv"
    assert recs[0].utility == "water"


def test_extractor_skips_when_no_settlement_and_no_default():
    from scraper import llm_extract
    data = {"outages": [{
        "settlement": "", "area": "x", "reason": None,
        "date_from": "2026-07-15", "date_to": "2026-07-15",
        "time_from": "09:00", "time_to": "17:00", "working_days_only": False,
    }]}
    recs = llm_extract._map_outages(
        data, region=None, kec=None, source_url=None, raw_text="RAW",
        default_city=None, provider="evn", utility="power",
    )
    assert recs == []


@pytest.mark.integration
def test_vik_live_extraction():
    """Real model on a real ViK notice: recovers the street and the water
    outage window, defaulting the city to Пловдив."""
    from scraper.llm_extract import _ollama_chat
    try:
        _ollama_chat("ping")
    except Exception:
        pytest.skip("Ollama not reachable")

    text = vik._to_text(VIK_HTML.read_text(encoding="utf-8"))
    blocks = _split_announcements(text)
    raya = next(b for b in blocks if "Рая" in b)
    recs = vik.extract_outages(
        raya, source_url="src", system_prompt=vik.WATER_SYSTEM_PROMPT,
        default_city="гр. Пловдив", provider="vik_plovdiv", utility="water",
    )
    assert recs
    assert recs[0].utility == "water"
    assert "Пловдив" in recs[0].city
    assert "Рая" in recs[0].area_text
