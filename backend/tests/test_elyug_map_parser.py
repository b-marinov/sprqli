"""Tests for the elyug map scraper *plumbing*: splitting a page into entries,
calling the LLM extractor per entry, de-duplicating, and looping the 9 region
pages. The LLM extractor is monkeypatched so these run offline; real prose
extraction is covered by test_llm_extract.py and the integration test below.
"""

from datetime import datetime
from pathlib import Path

import pytest

from scraper import elyug_map
from scraper.base import PlannedOutageRecord
from scraper.elyug_map import _group_entries, fetch_map_outages, parse_map_outages

FIX = Path(__file__).parent / "fixtures"
MAP_TXT = FIX / "elyug_map.txt"
MAP_HTML = FIX / "elyug_map.html"
# Real page captured from abschaltung4.asp (Пловдив region), windows-1251.
REAL = FIX / "elyug_abschaltung_plovdiv.html"


def _fake_extractor(calls):
    """Deterministic stand-in for the LLM: one record per entry, echoing the
    plumbed-through region/kec/source_url so tests can assert propagation."""

    def extract(address, region=None, kec=None, source_url=None,
                term=None, dates=None):
        calls.append({"address": address, "region": region, "kec": kec,
                      "source_url": source_url, "term": term, "dates": dates})
        return [PlannedOutageRecord(
            provider="evn",
            city=f"city:{region}",
            area_text=address[:24],
            start_time=datetime(2026, 7, 13, 8, 0),
            end_time=datetime(2026, 7, 13, 17, 0),
            reason=None,
            source_url=source_url,
            raw_text=address,
            region=region,
            kec=kec,
        )]

    return extract


# --- page -> entries (structural, no LLM) -----------------------------------

def test_group_entries_splits_real_page_into_eight():
    text = elyug_map._to_text(REAL.read_text(encoding="utf-8"))
    entries = _group_entries(text)
    assert len(entries) == 8
    assert all(e.get("address") for e in entries)
    assert entries[0]["region"] == "ПЛОВДИВ"


def test_to_text_strips_leaked_script_source():
    html = (
        "<table><tr><td>Адрес(и)</td><td>С. ТЕСТ</td></tr></table>"
        "<script>if (Recordset1.Fields.Item('erp').Value = '') then</script>"
    )
    text = elyug_map._to_text(html)
    assert "Recordset1" not in text
    assert "С. ТЕСТ" in text


# --- parse_map_outages plumbing (LLM mocked) --------------------------------

def test_parse_calls_extractor_per_entry_and_propagates(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(elyug_map, "extract_outages", _fake_extractor(calls))

    records = parse_map_outages(REAL.read_text(encoding="utf-8"), source_url="SRC")

    assert len(calls) == 8  # one extractor call per entry
    assert records[0].source_url == "SRC"
    assert records[0].region == "ПЛОВДИВ"
    assert all(c["source_url"] == "SRC" for c in calls)


def test_parse_dedupes_identical_records(monkeypatch):
    # Extractor that always returns the same record -> dedup collapses to one.
    def same(address, region=None, kec=None, source_url=None, term=None, dates=None):
        return [PlannedOutageRecord(
            provider="evn", city="с. Тест", area_text="ул. Едно",
            start_time=datetime(2026, 7, 13, 8, 0),
            end_time=datetime(2026, 7, 13, 17, 0),
            reason=None, source_url=source_url, raw_text="x",
            region=region, kec=None,
        )]

    monkeypatch.setattr(elyug_map, "extract_outages", same)
    records = parse_map_outages(REAL.read_text(encoding="utf-8"))
    assert len(records) == 1


def test_no_entries_returns_empty():
    # No field labels -> no entries -> extractor never called.
    assert parse_map_outages("<html><body><p>Няма изключвания.</p></body></html>") == []


# --- 9-region live scraper loop (Session + LLM mocked) ----------------------

def test_fetch_map_outages_loops_nine_regions(monkeypatch):
    raw = REAL.read_text(encoding="utf-8")
    content = raw.encode("windows-1251", errors="replace")
    fetched: list[str] = []

    class _Resp:
        def __init__(self):
            self.content = content

        def raise_for_status(self):
            pass

    class _Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, timeout=30):
            fetched.append(url)
            return _Resp()

    monkeypatch.setattr("scraper.elyug_map.requests.Session", lambda: _Session())
    monkeypatch.setattr(elyug_map, "extract_outages", _fake_extractor([]))

    records = fetch_map_outages("https://example.test/abschaltung_bg/")

    assert len(fetched) == 9  # one GET per region page
    assert fetched[0].endswith("abschaltung1.asp")
    assert fetched[-1].endswith("abschaltung9.asp")
    # 9 identical pages -> deduped to a single page's worth (8 entries).
    assert len(records) == 8
    assert records[0].source_url.endswith("Planned_shutdowns.aspx")


# --- opt-in integration: real page through the real model -------------------

@pytest.mark.integration
def test_real_page_end_to_end_with_ollama():
    """Skipped unless Ollama is reachable. The real Пловдив page through the
    real model must recover both the clean (Тополово) and the buried (Ягодово,
    written as 'ТП 5 ЯГОДОВО') settlements."""
    from scraper.llm_extract import _ollama_chat
    try:
        _ollama_chat("ping")
    except Exception:
        pytest.skip("Ollama not reachable")

    records = parse_map_outages(REAL.read_text(encoding="utf-8"), source_url="src")
    cities = {r.city for r in records}
    assert any("Тополово" in c for c in cities), cities
    assert any("Ягодово" in c for c in cities), cities
