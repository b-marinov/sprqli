"""Running scrapers on demand and recording what happened.

Every execution writes a ``ScrapeRun`` row, which is both the status shown in
the UI and the visible log. A manual trigger runs in a plain background thread
(not APScheduler) so it works even when scheduled scraping is disabled.

The Ollama health check exists because that is the failure mode that silently
kills extraction: when Ollama is down every announcement is skipped and the app
just looks empty.
"""

import logging
import threading
import urllib.error
import urllib.request
from datetime import datetime

from .config import settings
from .db import SessionLocal
from .models import ScrapeRun
from .storage import store_records

logger = logging.getLogger(__name__)

# Providers a manual refresh can target: key -> (provider id, fetch callable).
# Imports are lazy so this module stays cheap to import.


def _fetch_evn():
    from scraper.elyug_map import fetch_map_outages

    return fetch_map_outages(settings.evn_shutdowns_base_url)


def _fetch_vik():
    from scraper.vik import fetch_water_outages

    return fetch_water_outages()


SCRAPERS: dict[str, tuple[str, object]] = {
    "evn": ("evn", _fetch_evn),
    "vik": ("vik_plovdiv", _fetch_vik),
}

# Providers with a run in flight, guarded so a second trigger can't pile on.
_running: set[str] = set()
_lock = threading.Lock()


def is_running(provider_id: str) -> bool:
    with _lock:
        return provider_id in _running


def running_providers() -> set[str]:
    with _lock:
        return set(_running)


def _spawn(fn) -> None:
    """Run fn in a daemon thread (patched to run inline in tests)."""
    threading.Thread(target=fn, daemon=True).start()


def start_scrape(key: str) -> int | None:
    """Begin a scrape for ``key``. Returns the run id, or None if already
    running. Raises KeyError for an unknown provider."""
    provider_id, fetch = SCRAPERS[key]
    with _lock:
        if provider_id in _running:
            return None
        _running.add(provider_id)

    db = SessionLocal()
    try:
        run = ScrapeRun(
            provider=provider_id, started_at=datetime.now(), status="running"
        )
        db.add(run)
        db.commit()
        run_id = run.id
    finally:
        db.close()

    _spawn(lambda: _execute(run_id, provider_id, fetch))
    return run_id


def _execute(run_id: int, provider_id: str, fetch) -> None:
    """Do the work and close out the run row — always, including on failure."""
    db = SessionLocal()
    parsed = added = 0
    error = None
    try:
        records = fetch()
        parsed = len(records)
        added = store_records(db, records)
        from .geocode import backfill_geocodes

        backfill_geocodes(db)
    except Exception as exc:  # recorded, never raised out of the thread
        error = f"{type(exc).__name__}: {exc}"
        logger.exception("scrape failed for %s", provider_id)
    finally:
        try:
            run = db.get(ScrapeRun, run_id)
            if run is not None:
                run.status = "failed" if error else "ok"
                run.parsed, run.added, run.error = parsed, added, error
                run.finished_at = datetime.now()
                db.commit()
        finally:
            db.close()
            with _lock:
                _running.discard(provider_id)


def ollama_reachable() -> bool:
    """Quick liveness ping. Never raises — a down Ollama is a status, not an
    error path."""
    try:
        req = urllib.request.Request(
            settings.ollama_url.rstrip("/") + "/api/tags"
        )
        with urllib.request.urlopen(req, timeout=3):
            return True
    except Exception:
        return False
