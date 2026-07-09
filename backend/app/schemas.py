from datetime import datetime

from pydantic import BaseModel, Field


class PlannedOutageOut(BaseModel):
    found: bool = True
    provider: str
    city: str
    area_text: str
    start: datetime
    end: datetime
    reason: str | None = None
    source_url: str | None = None


class NearbyReportsOut(BaseModel):
    count: int
    last_report_minutes_ago: int | None = None


class CheckResponse(BaseModel):
    planned_outage: PlannedOutageOut | None = None
    user_reports_nearby: NearbyReportsOut


class ReportIn(BaseModel):
    city: str = Field(min_length=1, max_length=100)
    area: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class ReportResponse(BaseModel):
    ok: bool
    reports_nearby_last_hour: int
