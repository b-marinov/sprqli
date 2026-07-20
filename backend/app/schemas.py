from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class PlannedOutageOut(BaseModel):
    found: bool = True
    provider: str
    city: str
    area_text: str
    start: datetime
    end: datetime
    reason: str | None = None
    source_url: str | None = None
    region: str | None = None
    kec: str | None = None


class NearbyReportsOut(BaseModel):
    count: int
    last_report_minutes_ago: int | None = None


class CheckResponse(BaseModel):
    planned_outage: PlannedOutageOut | None = None
    user_reports_nearby: NearbyReportsOut


class ReportIn(BaseModel):
    # City may be omitted for GPS-based reports: it is then inferred from
    # the nearest gazetteer place (see POST /report).
    city: str | None = Field(default=None, max_length=100)
    area: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    # Anonymous browser-scoped id, so the reporter can later delete this report.
    client_id: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _require_city_or_coords(self):
        has_coords = self.lat is not None and self.lng is not None
        if not (self.city and self.city.strip()) and not has_coords:
            raise ValueError("Подай city или GPS координати (lat + lng).")
        return self


class ReportResponse(BaseModel):
    ok: bool
    reports_nearby_last_hour: int
    city: str | None = None
    area: str | None = None
    id: int | None = None


class DeleteResponse(BaseModel):
    ok: bool


class MapOutage(BaseModel):
    id: int
    provider: str
    utility: str = "power"  # 'power' | 'water'
    city: str
    area_text: str
    start: datetime
    end: datetime
    reason: str | None = None
    region: str | None = None
    kec: str | None = None
    status: str  # 'active' = happening now, 'upcoming' = announced for later
    lat: float
    lng: float
    radius_m: int
    # Geocoded street points; when present the frontend draws small circles at
    # each point instead of the settlement-wide zone (lat/lng = their centroid).
    points: list[tuple[float, float]] | None = None
    point_radius_m: int = 150
    # True when only the whole settlement is known (no street/quarter/village
    # precision) — the map draws a faint "approximate" zone, not a solid disc.
    approximate: bool = False


class MapReport(BaseModel):
    id: int
    lat: float
    lng: float
    minutes_ago: int
    # 'gps' = reporter shared coordinates; 'area' = placed at the centroid
    # of the reported city/quarter
    location_source: str
    # True when this report belongs to the requesting browser (client_id match),
    # so the frontend can offer a delete control.
    mine: bool = False


class MapReportZone(BaseModel):
    lat: float
    lng: float
    radius_m: int
    count: int
    minutes_ago: int  # age of the freshest report in the zone


class MapResponse(BaseModel):
    outages: list[MapOutage]
    reports: list[MapReport]
    report_zones: list[MapReportZone] = []
    generated_at: datetime


class ParserStatus(BaseModel):
    provider: str
    name: str
    running: bool
    last_started: datetime | None = None
    last_finished: datetime | None = None
    last_status: str | None = None  # 'ok' | 'failed' | None (never run)
    last_parsed: int | None = None
    last_added: int | None = None
    last_error: str | None = None
    current_outages: int = 0


class ScrapeRunLog(BaseModel):
    provider: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    parsed: int = 0
    added: int = 0
    error: str | None = None


class StatusResponse(BaseModel):
    ollama_ok: bool
    parsers: list[ParserStatus]
    recent_runs: list[ScrapeRunLog]


class ScrapeTriggerResponse(BaseModel):
    ok: bool = True
    run_id: int
