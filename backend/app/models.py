from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class PlannedOutage(Base):
    __tablename__ = "planned_outages"
    __table_args__ = (
        # Identity is anchored on the stable *source* text hash, not the
        # LLM-transcribed area_text (which varies between scrapes), so the same
        # announcement doesn't re-insert every cycle.
        UniqueConstraint(
            "provider", "city", "start_time", "source_hash", name="uq_outage_identity"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(Text)  # 'evn' | 'vik_plovdiv' | …
    # 'power' (electricity) or 'water' (ВиК) — drives map colour/icon/filter.
    utility: Mapped[str] = mapped_column(Text, server_default="power")
    city: Mapped[str] = mapped_column(Text)
    # Raw text of the affected streets/quarters exactly as announced.
    area_text: Mapped[str] = mapped_column(Text)
    start_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime] = mapped_column(DateTime)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Populated only by the elyug map/label parser (Област / КЕЦ); nullable so
    # sentence-format records are unaffected.
    region: Mapped[str | None] = mapped_column(Text, nullable=True)
    kec: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SHA-1 of the stable source announcement text (pre-LLM), used as the dedup
    # identity so re-scrapes with different LLM transcription don't duplicate.
    source_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # JSON [[lat, lng], ...] of geocoded points (filled by the geocode backfill
    # after scraping); NULL = not yet processed, "[]" = processed, none found.
    geo_points: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How geo_points were resolved: 'streets' (small per-street circles) or
    # 'settlement' (one village-level circle); NULL when none found.
    geo_kind: Mapped[str | None] = mapped_column(Text, nullable=True)


class GeocodeCache(Base):
    """Street-geocoding results (incl. negative ones). Street locations are
    stable, so entries never expire. Keyed by normalized 'city|street'."""

    __tablename__ = "geocode_cache"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    found: Mapped[bool] = mapped_column(Integer)  # SQLite has no real bool
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ScrapeRun(Base):
    """One scraper execution — powers the status panel and its log."""

    __tablename__ = "scrape_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(Text)  # 'evn' | 'vik_plovdiv'
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(Text)  # 'running' | 'ok' | 'failed'
    parsed: Mapped[int] = mapped_column(Integer, default=0)
    added: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class UserReport(Base):
    __tablename__ = "user_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city: Mapped[str] = mapped_column(Text)
    area: Mapped[str | None] = mapped_column(Text, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    reported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # Salted hash of the reporter IP, used only for rate limiting. Raw IPs are
    # never stored.
    ip_hash: Mapped[str] = mapped_column(Text)
    # Salted hash of the browser-scoped client id, so a reporter can delete their
    # own (anonymous) reports without accounts. Nullable for legacy rows.
    client_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
