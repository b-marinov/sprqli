from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import PlannedOutage


def store_records(db: Session, records) -> int:
    """Insert parsed outage records, skipping ones already present
    (same provider + city + area_text + start_time). Returns count added."""
    added = 0
    for rec in records:
        exists = db.scalar(
            select(PlannedOutage.id)
            .where(
                PlannedOutage.provider == rec.provider,
                PlannedOutage.city == rec.city,
                PlannedOutage.area_text == rec.area_text,
                PlannedOutage.start_time == rec.start_time,
            )
            .limit(1)
        )
        if exists:
            continue
        db.add(
            PlannedOutage(
                provider=rec.provider,
                city=rec.city,
                area_text=rec.area_text,
                start_time=rec.start_time,
                end_time=rec.end_time,
                reason=rec.reason,
                source_url=rec.source_url,
                region=rec.region,
                kec=rec.kec,
            )
        )
        added += 1
    db.commit()
    return added
