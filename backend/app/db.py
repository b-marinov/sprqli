import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:") or ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    Base.metadata.create_all(engine)
    _migrate(engine)


def _migrate(eng) -> None:
    """Additive mini-migrations: create_all doesn't ALTER existing tables."""
    from sqlalchemy import inspect, text

    cols = {c["name"] for c in inspect(eng).get_columns("planned_outages")}
    with eng.begin() as conn:
        if "geo_points" not in cols:
            conn.execute(text("ALTER TABLE planned_outages ADD COLUMN geo_points TEXT"))
        if "utility" not in cols:
            conn.execute(text(
                "ALTER TABLE planned_outages ADD COLUMN utility TEXT "
                "NOT NULL DEFAULT 'power'"
            ))
        if "source_hash" not in cols:
            conn.execute(text("ALTER TABLE planned_outages ADD COLUMN source_hash TEXT"))
        if "geo_kind" not in cols:
            conn.execute(text("ALTER TABLE planned_outages ADD COLUMN geo_kind TEXT"))
            # One-time reconciliation (runs only when the column is first added):
            # label rows already geocoded by streets, and reset the "processed,
            # empty" rows to NULL so the next backfill retries them with the new
            # settlement fallback.
            conn.execute(text(
                "UPDATE planned_outages SET geo_kind='streets' "
                "WHERE geo_points IS NOT NULL AND geo_points NOT IN ('[]','null')"
            ))
            conn.execute(text(
                "UPDATE planned_outages SET geo_points=NULL "
                "WHERE geo_points IN ('[]','null')"
            ))

        _drop_stale_identity_constraint(conn)


# Columns copied when the table is rebuilt. Keep in sync with the model; a
# missing name here would silently drop that column's data. The SELECT side
# COALESCEs the columns that are NOT NULL in the new schema but may be NULL in
# legacy rows — otherwise INSERT OR IGNORE would quietly discard those rows.
_OUTAGE_COLUMNS = (
    "id, provider, utility, city, area_text, start_time, end_time, reason, "
    "source_url, region, kec, scraped_at, geo_points, geo_kind, source_hash"
)
_OUTAGE_SELECT = (
    "id, provider, COALESCE(utility, 'power'), city, area_text, start_time, "
    "end_time, reason, source_url, region, kec, "
    "COALESCE(scraped_at, CURRENT_TIMESTAMP), geo_points, geo_kind, source_hash"
)


def _drop_stale_identity_constraint(conn) -> None:
    """Replace the pre-source_hash UNIQUE(provider, city, area_text, start_time).

    That old constraint blocks legitimate inserts now that identity is anchored
    on source_hash: a re-scraped announcement whose LLM area_text differs gets a
    new source_hash (so the dedup check passes) but still collides on the stale
    tuple. SQLite cannot drop a constraint, so the table is rebuilt.
    """
    import re

    from sqlalchemy import text

    ddl = conn.execute(
        text("SELECT sql FROM sqlite_master WHERE type='table' AND name='planned_outages'")
    ).scalar() or ""
    if not re.search(r"UNIQUE\s*\([^)]*area_text[^)]*\)", ddl, re.IGNORECASE):
        return  # already the new identity

    from . import models  # noqa: F401  (ensure the table is registered)

    conn.execute(text("ALTER TABLE planned_outages RENAME TO planned_outages_old"))
    Base.metadata.tables["planned_outages"].create(conn)
    before = conn.execute(text("SELECT count(*) FROM planned_outages_old")).scalar()
    # OR IGNORE: rows colliding under the new identity are true duplicates.
    conn.execute(text(
        f"INSERT OR IGNORE INTO planned_outages ({_OUTAGE_COLUMNS}) "
        f"SELECT {_OUTAGE_SELECT} FROM planned_outages_old"
    ))
    after = conn.execute(text("SELECT count(*) FROM planned_outages")).scalar()
    conn.execute(text("DROP TABLE planned_outages_old"))
    if after < before:
        logger.info(
            "identity migration: %d rows -> %d (%d duplicate(s) collapsed)",
            before, after, before - after,
        )


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
