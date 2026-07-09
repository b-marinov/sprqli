from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class PlannedOutageRecord:
    provider: str
    city: str
    area_text: str
    start_time: datetime
    end_time: datetime
    reason: str | None
    source_url: str | None
    raw_text: str | None = None
