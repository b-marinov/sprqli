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
        # elyug now serves the map/label format; fetch_map_outages GETs the
        # page and parses it (with an ASP.NET postback fallback).
        records = fetch_map_outages(settings.evn_planned_outages_url)
    except Exception:
        logger.exception("EVN scrape failed")
        return
    db = SessionLocal()
    try:
        added = store_records(db, records)
        logger.info("EVN scrape: %d records parsed, %d new", len(records), added)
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
    scheduler.start()
    scrape_job()  # run once at startup
    return scheduler
