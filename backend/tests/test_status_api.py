"""Parser status, manual refresh trigger and run log."""

from datetime import datetime, timedelta

from app import scraperuns
from app.db import SessionLocal
from app.models import PlannedOutage, ScrapeRun


def _clear():
    db = SessionLocal()
    try:
        db.query(ScrapeRun).delete()
        db.query(PlannedOutage).delete()
        db.commit()
    finally:
        db.close()
    scraperuns._running.clear()


# --- manual trigger ---------------------------------------------------------

def test_trigger_starts_run_and_returns_202(client, monkeypatch):
    _clear()
    calls = []
    # Run the job inline instead of a thread so the test is deterministic.
    monkeypatch.setattr(scraperuns, "_spawn", lambda fn: fn())
    monkeypatch.setattr(scraperuns, "SCRAPERS", {
        "vik": ("vik_plovdiv", lambda: calls.append(1) or [])
    })

    r = client.post("/scrape/vik")
    assert r.status_code == 202
    assert r.json()["run_id"]
    assert calls == [1]

    db = SessionLocal()
    try:
        run = db.query(ScrapeRun).one()
        assert run.provider == "vik_plovdiv"
        assert run.status == "ok"
        assert run.finished_at is not None
    finally:
        db.close()


def test_trigger_unknown_provider_is_404(client):
    _clear()
    assert client.post("/scrape/nope").status_code == 404


def test_concurrent_trigger_is_409(client, monkeypatch):
    _clear()
    monkeypatch.setattr(scraperuns, "_spawn", lambda fn: None)  # never finishes
    monkeypatch.setattr(scraperuns, "SCRAPERS", {"vik": ("vik_plovdiv", lambda: [])})

    assert client.post("/scrape/vik").status_code == 202
    assert client.post("/scrape/vik").status_code == 409  # already running


def test_failed_scrape_is_recorded_with_error(client, monkeypatch):
    _clear()
    def boom():
        raise RuntimeError("ollama down")

    monkeypatch.setattr(scraperuns, "_spawn", lambda fn: fn())
    monkeypatch.setattr(scraperuns, "SCRAPERS", {"vik": ("vik_plovdiv", boom)})

    assert client.post("/scrape/vik").status_code == 202
    db = SessionLocal()
    try:
        run = db.query(ScrapeRun).one()
        assert run.status == "failed"
        assert "ollama down" in run.error
        assert run.finished_at is not None
    finally:
        db.close()


# --- status -----------------------------------------------------------------

def test_status_reports_parsers_counts_and_log(client, monkeypatch):
    _clear()
    monkeypatch.setattr(scraperuns, "ollama_reachable", lambda: True)
    now = datetime.now()
    db = SessionLocal()
    try:
        db.add(PlannedOutage(
            provider="vik_plovdiv", utility="water", city="гр. Пловдив",
            area_text="ул. Тест", start_time=now,
            end_time=now + timedelta(hours=2), source_hash="h1",
        ))
        db.add(ScrapeRun(
            provider="vik_plovdiv", started_at=now - timedelta(minutes=5),
            finished_at=now - timedelta(minutes=4), status="ok",
            parsed=4, added=3,
        ))
        db.commit()
    finally:
        db.close()

    body = client.get("/status").json()
    assert body["ollama_ok"] is True
    parsers = {p["provider"]: p for p in body["parsers"]}
    vik = parsers["vik_plovdiv"]
    assert vik["running"] is False
    assert vik["last_status"] == "ok"
    assert vik["last_parsed"] == 4 and vik["last_added"] == 3
    assert vik["current_outages"] == 1
    assert len(body["recent_runs"]) == 1


def test_status_when_never_run(client, monkeypatch):
    _clear()
    monkeypatch.setattr(scraperuns, "ollama_reachable", lambda: False)
    body = client.get("/status").json()
    assert body["ollama_ok"] is False
    evn = {p["provider"]: p for p in body["parsers"]}["evn"]
    assert evn["last_status"] is None
    assert evn["running"] is False


def test_ollama_reachable_never_raises(monkeypatch):
    monkeypatch.setattr(
        scraperuns.urllib.request, "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("unreachable")),
    )
    assert scraperuns.ollama_reachable() is False
