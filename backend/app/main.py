from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db, init_db
from .geo import locate, nearest_place, round_coord
from .matching import find_planned_outage
from .models import PlannedOutage, UserReport
from .normalize import normalize_text, strip_type_words
from .providers import PROVIDERS, provider_for_city
from .rate_limit import client_ip, hash_ip, is_rate_limited
from .schemas import (
    CheckResponse,
    MapOutage,
    MapReport,
    MapResponse,
    NearbyReportsOut,
    PlannedOutageOut,
    ReportIn,
    ReportResponse,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler = None
    if settings.scrape_enabled:
        from .scheduler import start_scheduler

        scheduler = start_scheduler()
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Спира ли?", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # MVP: same-origin deploy planned; tighten later
    allow_methods=["*"],
    allow_headers=["*"],
)


def _nearby_reports(db: Session, city: str, area: str | None, now: datetime) -> NearbyReportsOut:
    cutoff = now - timedelta(minutes=settings.report_window_minutes)
    reports = db.scalars(
        select(UserReport).where(UserReport.reported_at >= cutoff)
    ).all()

    city_key = strip_type_words(normalize_text(city))
    area_key = strip_type_words(normalize_text(area)) if area else None

    def relevant(r: UserReport) -> bool:
        if strip_type_words(normalize_text(r.city)) != city_key:
            return False
        if area_key and r.area:
            return strip_type_words(normalize_text(r.area)) == area_key
        # A report without an area (or a check without one) still counts as
        # "someone in your city reported" — coarse but useful for MVP.
        return True

    matched = [r for r in reports if relevant(r)]
    last_minutes = None
    if matched:
        newest = max(r.reported_at for r in matched)
        last_minutes = max(0, int((now - newest).total_seconds() // 60))
    return NearbyReportsOut(count=len(matched), last_report_minutes_ago=last_minutes)


@app.get("/check", response_model=CheckResponse)
def check(
    city: str = Query(min_length=1, max_length=100),
    area: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
):
    now = datetime.now()
    outage = find_planned_outage(db, city, area, now)
    planned = None
    if outage is not None:
        planned = PlannedOutageOut(
            provider=outage.provider,
            city=outage.city,
            area_text=outage.area_text,
            start=outage.start_time,
            end=outage.end_time,
            reason=outage.reason,
            source_url=outage.source_url,
            region=outage.region,
            kec=outage.kec,
        )
    return CheckResponse(
        planned_outage=planned,
        user_reports_nearby=_nearby_reports(db, city, area, now),
    )


@app.post("/report", response_model=ReportResponse, status_code=201)
def report(payload: ReportIn, request: Request, db: Session = Depends(get_db)):
    now = datetime.now()
    ip_hash = hash_ip(client_ip(request))
    if is_rate_limited(db, ip_hash, now):
        raise HTTPException(
            status_code=429,
            detail=f"Само 1 сигнал на {settings.report_rate_limit_minutes} минути.",
        )
    city = (payload.city or "").strip()
    area = (payload.area or "").strip() or None
    lat = lng = None
    if payload.lat is not None and payload.lng is not None:
        # Coarsen to ~100 m before anything touches the DB (privacy).
        lat, lng = round_coord(payload.lat), round_coord(payload.lng)
        if not city:
            place = nearest_place(lat, lng)
            if place is None:
                raise HTTPException(
                    status_code=422,
                    detail="Локацията е извън познатите райони — подай град ръчно.",
                )
            city = place.city
            area = area or place.area

    db.add(
        UserReport(
            city=city,
            area=area,
            lat=lat,
            lng=lng,
            reported_at=now,
            ip_hash=ip_hash,
        )
    )
    db.commit()
    nearby = _nearby_reports(db, city, area, now)
    return ReportResponse(
        ok=True, reports_nearby_last_hour=nearby.count, city=city, area=area
    )


@app.get("/map", response_model=MapResponse)
def outage_map(db: Session = Depends(get_db)):
    """Everything the live map needs: planned-outage zones (circles at the
    gazetteer centroid of the announced city/quarter) and recent crowd
    reports (points). Frontend polls this every ~30s."""
    now = datetime.now()

    outages: list[MapOutage] = []
    for o in db.scalars(
        select(PlannedOutage)
        .where(PlannedOutage.end_time >= now)
        .order_by(PlannedOutage.start_time)
    ):
        place = locate(o.city, o.area_text)
        if place is None:
            continue  # not in the gazetteer yet — shown in /check but not on the map
        outages.append(
            MapOutage(
                id=o.id,
                provider=o.provider,
                city=o.city,
                area_text=o.area_text,
                start=o.start_time,
                end=o.end_time,
                reason=o.reason,
                region=o.region,
                kec=o.kec,
                status="active" if o.start_time <= now else "upcoming",
                lat=place.lat,
                lng=place.lng,
                radius_m=place.radius_m,
            )
        )

    cutoff = now - timedelta(minutes=settings.report_window_minutes)
    reports: list[MapReport] = []
    for r in db.scalars(select(UserReport).where(UserReport.reported_at >= cutoff)):
        if r.lat is not None and r.lng is not None:
            lat, lng, source = r.lat, r.lng, "gps"
        else:
            place = locate(r.city, r.area)
            if place is None:
                continue
            lat, lng, source = place.lat, place.lng, "area"
        reports.append(
            MapReport(
                lat=lat,
                lng=lng,
                minutes_ago=max(0, int((now - r.reported_at).total_seconds() // 60)),
                location_source=source,
            )
        )

    return MapResponse(outages=outages, reports=reports, generated_at=now)


@app.get("/providers")
def providers(city: str | None = Query(default=None)):
    if city:
        match = provider_for_city(city)
        return {"providers": PROVIDERS, "for_city": match}
    return {"providers": PROVIDERS}


@app.get("/healthz")
def healthz():
    return {"ok": True}
