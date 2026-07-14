from datetime import datetime, timedelta

from app.db import SessionLocal
from app.models import PlannedOutage


def _seed_outage(start, end):
    db = SessionLocal()
    try:
        db.add(
            PlannedOutage(
                provider="evn",
                city="гр. Пловдив",
                area_text="кв. Тракия, ул. „Съединение“ №1-15",
                start_time=start,
                end_time=end,
                reason="ремонтни дейности",
                source_url="https://example.org",
            )
        )
        db.commit()
    finally:
        db.close()


def test_check_finds_planned_outage(client):
    now = datetime.now()
    _seed_outage(now + timedelta(days=1), now + timedelta(days=1, hours=7))

    r = client.get("/check", params={"city": "Пловдив", "area": "Тракия"})
    assert r.status_code == 200
    data = r.json()
    assert data["planned_outage"]["found"] is True
    assert data["planned_outage"]["provider"] == "evn"
    assert data["user_reports_nearby"]["count"] == 0


def test_check_no_outage(client):
    r = client.get("/check", params={"city": "Пловдив", "area": "Кючук Париж"})
    assert r.status_code == 200
    assert r.json()["planned_outage"] is None


def test_report_flow_and_rate_limit(client):
    r = client.post("/report", json={"city": "Пловдив", "area": "Тракия"})
    assert r.status_code == 201
    assert r.json()["ok"] is True

    # Second report from the same IP within the window is rejected.
    r2 = client.post("/report", json={"city": "Пловдив", "area": "Тракия"})
    assert r2.status_code == 429

    # The report shows up on /check for the same area.
    chk = client.get("/check", params={"city": "Пловдив", "area": "Тракия"}).json()
    assert chk["user_reports_nearby"]["count"] == 1
    assert chk["user_reports_nearby"]["last_report_minutes_ago"] == 0

    # ...and not for another city.
    other = client.get("/check", params={"city": "Варна"}).json()
    assert other["user_reports_nearby"]["count"] == 0


def test_providers_lookup(client):
    r = client.get("/providers", params={"city": "Пловдив"})
    assert r.status_code == 200
    data = r.json()
    assert len(data["providers"]) == 4  # 3 ЕРП + ViK (water)
    assert data["for_city"]["id"] == "evn"


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}
