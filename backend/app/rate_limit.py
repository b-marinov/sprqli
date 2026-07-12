import hashlib
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import UserReport


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def hash_ip(ip: str) -> str:
    return hash_token(ip)


def hash_token(value: str) -> str:
    """Salted hash of an opaque token (reporter IP or browser client id). The
    raw value is never stored."""
    return hashlib.sha256(f"{settings.ip_hash_salt}:{value}".encode()).hexdigest()


def is_rate_limited(db: Session, ip_hash: str, now: datetime) -> bool:
    cutoff = now - timedelta(minutes=settings.report_rate_limit_minutes)
    recent = db.scalar(
        select(UserReport.id)
        .where(UserReport.ip_hash == ip_hash, UserReport.reported_at >= cutoff)
        .limit(1)
    )
    return recent is not None
