import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import scraperuns
from .config import settings
from .db import get_db, init_db
from .geo import cluster_points, haversine_m, locate, nearest_place, round_coord
from .matching import find_planned_outage
from .models import PlannedOutage, ScrapeRun, UserReport
from .normalize import normalize_text, strip_type_words
from .providers import PROVIDERS, provider_for_city
from .rate_limit import client_ip, hash_ip, hash_token, is_rate_limited
from .schemas import (
    CheckResponse,
    DeleteResponse,
    MapOutage,
    MapReport,
    MapReportZone,
    MapResponse,
    NearbyReportsOut,
    ParserStatus,
    PlannedOutageOut,
    ReportIn,
    ReportResponse,
    ScrapeRunLog,
    ScrapeTriggerResponse,
    StatusResponse,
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


app = FastAPI(title="Спря ли?", version="0.1.0", lifespan=lifespan)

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

    row = UserReport(
        city=city,
        area=area,
        lat=lat,
        lng=lng,
        reported_at=now,
        ip_hash=ip_hash,
        client_hash=hash_token(payload.client_id) if payload.client_id else None,
    )
    db.add(row)
    db.commit()
    nearby = _nearby_reports(db, city, area, now)
    return ReportResponse(
        ok=True,
        reports_nearby_last_hour=nearby.count,
        city=city,
        area=area,
        id=row.id,
    )


@app.delete("/report/{report_id}", response_model=DeleteResponse)
def delete_report(
    report_id: int, client_id: str = Query(...), db: Session = Depends(get_db)
):
    """Delete an anonymous report — allowed only from the browser that created
    it (matching client_id). Not rate-limited."""
    row = db.get(UserReport, report_id)
    if row is None or row.client_hash != hash_token(client_id):
        raise HTTPException(status_code=404, detail="Сигналът не е намерен.")
    db.delete(row)
    db.commit()
    return DeleteResponse(ok=True)


@app.get("/map", response_model=MapResponse)
def outage_map(
    client_id: str | None = Query(default=None), db: Session = Depends(get_db)
):
    """Everything the live map needs: planned-outage zones (circles at the
    gazetteer centroid of the announced city/quarter) and recent crowd reports.
    Dense clusters of reports collapse into a single "probable outage" zone; the
    caller's own reports (client_id match) always stay individual so they can be
    deleted. Frontend polls this every ~30s."""
    now = datetime.now()

    outages: list[MapOutage] = []
    for o in db.scalars(
        select(PlannedOutage)
        .where(PlannedOutage.end_time >= now)
        .order_by(PlannedOutage.start_time)
    ):
        geo = json.loads(o.geo_points) if o.geo_points else []
        points = [tuple(p) for p in geo]
        place = locate(o.city, o.area_text)
        # Priority: geocoded streets (precise) > a known gazetteer quarter >
        # geocoded settlement centroid > gazetteer city > drop. Quarter beats
        # the settlement fallback so Plovdiv's кв.-level zones don't regress.
        map_points = None
        point_radius_m = 150
        approximate = False
        if o.geo_kind == "streets" and points:
            lat = sum(p[0] for p in points) / len(points)
            lng = sum(p[1] for p in points) / len(points)
            radius_m = 300
            map_points = points
        elif place is not None and place.area is not None:
            lat, lng, radius_m = place.lat, place.lng, place.radius_m
        elif o.geo_kind == "settlement" and points:
            lat, lng = points[0]
            radius_m = 800
            map_points = points
            point_radius_m = 800
        elif place is not None:
            # Only the whole settlement is known — no street/quarter precision.
            # Flag it so the map draws a faint "approximate" zone instead of a
            # solid disc over the entire city.
            lat, lng, radius_m = place.lat, place.lng, place.radius_m
            approximate = True
        else:
            continue  # not locatable — shown in /check, not on the map
        outages.append(
            MapOutage(
                id=o.id,
                provider=o.provider,
                utility=o.utility,
                city=o.city,
                area_text=o.area_text,
                start=o.start_time,
                end=o.end_time,
                reason=o.reason,
                region=o.region,
                kec=o.kec,
                status="active" if o.start_time <= now else "upcoming",
                lat=lat,
                lng=lng,
                radius_m=radius_m,
                points=map_points,
                point_radius_m=point_radius_m,
                approximate=approximate,
            )
        )

    cutoff = now - timedelta(minutes=settings.report_window_minutes)
    caller_hash = hash_token(client_id) if client_id else None

    resolved: list[dict] = []
    for r in db.scalars(select(UserReport).where(UserReport.reported_at >= cutoff)):
        if r.lat is not None and r.lng is not None:
            lat, lng, source = r.lat, r.lng, "gps"
        else:
            place = locate(r.city, r.area)
            if place is None:
                continue
            lat, lng, source = place.lat, place.lng, "area"
        resolved.append(
            {
                "id": r.id,
                "lat": lat,
                "lng": lng,
                "source": source,
                "minutes_ago": max(0, int((now - r.reported_at).total_seconds() // 60)),
                "mine": caller_hash is not None and r.client_hash == caller_hash,
            }
        )

    def _point(x: dict) -> MapReport:
        return MapReport(
            id=x["id"],
            lat=x["lat"],
            lng=x["lng"],
            minutes_ago=x["minutes_ago"],
            location_source=x["source"],
            mine=x["mine"],
        )

    reports: list[MapReport] = []
    zones: list[MapReportZone] = []
    # The caller's own reports always stay individual (so they can be deleted).
    reports.extend(_point(x) for x in resolved if x["mine"])
    others = [x for x in resolved if not x["mine"]]

    clusters = cluster_points(
        [(x["lat"], x["lng"], i) for i, x in enumerate(others)],
        settings.report_cluster_radius_m,
    )
    for cluster in clusters:
        members = [others[idx] for _, _, idx in cluster]
        if len(members) < settings.report_cluster_threshold:
            reports.extend(_point(m) for m in members)
            continue
        clat = sum(m["lat"] for m in members) / len(members)
        clng = sum(m["lng"] for m in members) / len(members)
        spread = max(haversine_m(clat, clng, m["lat"], m["lng"]) for m in members)
        zones.append(
            MapReportZone(
                lat=clat,
                lng=clng,
                radius_m=int(min(1500, max(settings.report_cluster_radius_m, spread))),
                count=len(members),
                minutes_ago=min(m["minutes_ago"] for m in members),
            )
        )

    return MapResponse(
        outages=outages, reports=reports, report_zones=zones, generated_at=now
    )


@app.get("/providers")
def providers(city: str | None = Query(default=None)):
    if city:
        match = provider_for_city(city)
        return {"providers": PROVIDERS, "for_city": match}
    return {"providers": PROVIDERS}


@app.post("/scrape/{provider}", response_model=ScrapeTriggerResponse, status_code=202)
def trigger_scrape(provider: str):
    """Kick off a scrape in the background. 409 if that parser is already
    running — refreshing twice must not pile up work."""
    try:
        run_id = scraperuns.start_scrape(provider)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Непознат парсер: {provider}")
    if run_id is None:
        raise HTTPException(status_code=409, detail="Парсерът вече се изпълнява.")
    return ScrapeTriggerResponse(run_id=run_id)


# Display names for the status panel, by provider id.
_PARSER_NAMES = {
    "evn": "⚡ Електроразпределение Юг (EVN)",
    "vik_plovdiv": "💧 ВиК Пловдив",
}


@app.get("/status", response_model=StatusResponse)
def status(db: Session = Depends(get_db)):
    """Per-parser health, counts and the recent run log."""
    now = datetime.now()
    active = scraperuns.running_providers()

    parsers: list[ParserStatus] = []
    for provider_id, name in _PARSER_NAMES.items():
        last = db.scalars(
            select(ScrapeRun)
            .where(ScrapeRun.provider == provider_id, ScrapeRun.status != "running")
            .order_by(ScrapeRun.started_at.desc())
            .limit(1)
        ).first()
        current = db.scalar(
            select(func.count(PlannedOutage.id)).where(
                PlannedOutage.provider == provider_id,
                PlannedOutage.end_time >= now,
            )
        )
        parsers.append(ParserStatus(
            provider=provider_id,
            name=name,
            running=provider_id in active,
            last_started=last.started_at if last else None,
            last_finished=last.finished_at if last else None,
            last_status=last.status if last else None,
            last_parsed=last.parsed if last else None,
            last_added=last.added if last else None,
            last_error=last.error if last else None,
            current_outages=current or 0,
        ))

    recent = db.scalars(
        select(ScrapeRun).order_by(ScrapeRun.started_at.desc()).limit(10)
    ).all()
    return StatusResponse(
        ollama_ok=scraperuns.ollama_reachable(),
        parsers=parsers,
        recent_runs=[ScrapeRunLog(
            provider=r.provider, started_at=r.started_at, finished_at=r.finished_at,
            status=r.status, parsed=r.parsed or 0, added=r.added or 0, error=r.error,
        ) for r in recent],
    )


@app.get("/healthz")
def healthz():
    return {"ok": True}
