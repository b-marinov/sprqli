from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings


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
    if "geo_points" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE planned_outages ADD COLUMN geo_points TEXT"))


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
