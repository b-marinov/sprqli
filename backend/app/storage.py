import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import PlannedOutage


def _source_hash(rec) -> str:
    """Identity anchor: hash of the stable *source* text (the raw announcement
    blob), not the LLM-transcribed area_text. Falls back to area_text for
    records that carry no raw_text (e.g. the sentence parser)."""
    basis = rec.raw_text if rec.raw_text else rec.area_text
    return hashlib.sha1((basis or "").encode("utf-8")).hexdigest()


def store_records(db: Session, records) -> int:
    """Insert parsed outage records, skipping ones already present. Identity is
    (provider, city, start_time, source_hash) — the source-text hash keeps the
    same announcement from re-inserting each scrape when the LLM transcribes the
    area_text slightly differently. Returns count added."""
    added = 0
    for rec in records:
        src_hash = _source_hash(rec)
        exists = db.scalar(
            select(PlannedOutage.id)
            .where(
                PlannedOutage.provider == rec.provider,
                PlannedOutage.city == rec.city,
                PlannedOutage.start_time == rec.start_time,
                PlannedOutage.source_hash == src_hash,
            )
            .limit(1)
        )
        if exists:
            continue
        db.add(
            PlannedOutage(
                provider=rec.provider,
                utility=getattr(rec, "utility", "power"),
                city=rec.city,
                area_text=rec.area_text,
                start_time=rec.start_time,
                end_time=rec.end_time,
                reason=rec.reason,
                source_url=rec.source_url,
                region=rec.region,
                kec=rec.kec,
                source_hash=src_hash,
            )
        )
        added += 1
    db.commit()
    return added
