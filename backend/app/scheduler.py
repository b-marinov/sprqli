"""Periodic scraping via APScheduler.

Planned outages are announced 1–7 days ahead, so a 1–2 hour interval is
plenty. The scheduler only runs when SCRAPE_ENABLED=true (see config.py —
off by default until the provider's terms are verified).
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from .config import settings
from .db import SessionLocal
from .storage import store_records

logger = logging.getLogger(__name__)


def scrape_job() -> None:
    from scraper.elyug_map import fetch_map_outages

    try:
        # The outage data lives in the legacy per-region pages; fetch_map_outages
        # GETs all 9 ЕР-Юг region pages (windows-1251) and parses them.
        records = fetch_map_outages(settings.evn_shutdowns_base_url)
    except Exception:
        logger.exception("EVN scrape failed")
        return
    db = SessionLocal()
    try:
        added = store_records(db, records)
        logger.info("EVN scrape: %d records parsed, %d new", len(records), added)
        from .geocode import backfill_geocodes

        geocoded = backfill_geocodes(db)
        logger.info("geocode backfill: %d outages processed", geocoded)
    finally:
        db.close()


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        scrape_job,
        "interval",
        minutes=settings.scrape_interval_minutes,
        next_run_time=None,
    )
    # Run once at startup, but in the scheduler thread — a full scrape makes many
    # (slow) LLM calls, so doing it synchronously here would block app startup
    # and fail the container healthcheck.
    scheduler.add_job(scrape_job)
    scheduler.start()
    return scheduler
