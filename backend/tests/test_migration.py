"""The pre-source_hash UNIQUE(provider, city, area_text, start_time) must be
replaced, or re-scraped announcements whose LLM area_text differs collide on it
even though the new source_hash identity says they are distinct."""

import re

from sqlalchemy import create_engine, text

from app.db import _drop_stale_identity_constraint

OLD_TABLE_DDL = """
CREATE TABLE planned_outages (
    id INTEGER NOT NULL PRIMARY KEY,
    provider TEXT NOT NULL,
    utility TEXT DEFAULT 'power',
    city TEXT NOT NULL,
    area_text TEXT NOT NULL,
    start_time DATETIME NOT NULL,
    end_time DATETIME NOT NULL,
    reason TEXT,
    source_url TEXT,
    region TEXT,
    kec TEXT,
    scraped_at DATETIME,
    geo_points TEXT,
    geo_kind TEXT,
    source_hash TEXT,
    CONSTRAINT uq_outage_identity UNIQUE (provider, city, area_text, start_time)
)
"""


def _legacy_engine():
    eng = create_engine("sqlite://")
    with eng.begin() as conn:
        conn.execute(text(OLD_TABLE_DDL))
        conn.execute(text(
            "INSERT INTO planned_outages (provider, utility, city, area_text, "
            "start_time, end_time, source_hash) VALUES "
            "('evn','power','гр. Садово','Институт тъкачни култури',"
            "'2026-07-17 08:30:00','2026-07-17 17:00:00','hash-a')"
        ))
    return eng


def test_stale_constraint_is_replaced_and_rows_survive():
    eng = _legacy_engine()
    with eng.begin() as conn:
        _drop_stale_identity_constraint(conn)
        ddl = conn.execute(text(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='planned_outages'"
        )).scalar()
        rows = conn.execute(text("SELECT city FROM planned_outages")).scalars().all()

    assert not re.search(r"UNIQUE\s*\([^)]*area_text[^)]*\)", ddl, re.IGNORECASE)
    assert "source_hash" in ddl
    assert rows == ["гр. Садово"]


def test_after_migration_same_tuple_different_hash_can_insert():
    """The exact case that was failing: same (provider, city, area_text,
    start_time) but a new source_hash must now be insertable."""
    eng = _legacy_engine()
    with eng.begin() as conn:
        _drop_stale_identity_constraint(conn)
        conn.execute(text(
            "INSERT INTO planned_outages (provider, utility, city, area_text, "
            "start_time, end_time, source_hash) VALUES "
            "('evn','power','гр. Садово','Институт тъкачни култури',"
            "'2026-07-17 08:30:00','2026-07-17 17:00:00','hash-b')"
        ))
        n = conn.execute(text("SELECT count(*) FROM planned_outages")).scalar()
    assert n == 2


def test_migration_is_idempotent():
    eng = _legacy_engine()
    with eng.begin() as conn:
        _drop_stale_identity_constraint(conn)
        _drop_stale_identity_constraint(conn)  # second run must be a no-op
        n = conn.execute(text("SELECT count(*) FROM planned_outages")).scalar()
    assert n == 1
