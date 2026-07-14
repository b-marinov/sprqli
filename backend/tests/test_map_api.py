from datetime import datetime, timedelta

from app.db import SessionLocal
from app.models import PlannedOutage, UserReport
from app.rate_limit import hash_token


def _seed_outage(city, area_text, start, end):
    db = SessionLocal()
    try:
        db.add(
            PlannedOutage(
                provider="evn", city=city, area_text=area_text,
                start_time=start, end_time=end, reason="ремонт", source_url=None,
            )
        )
        db.commit()
    finally:
        db.close()


def _seed_report(lat, lng, client_hash=None, minutes_ago=0):
    """Insert a crowd report directly (bypasses the per-IP rate limit that would
    block seeding many reports via POST)."""
    db = SessionLocal()
    try:
        db.add(
            UserReport(
                city="Пловдив", area=None, lat=lat, lng=lng,
                reported_at=datetime.now() - timedelta(minutes=minutes_ago),
                ip_hash="seed", client_hash=client_hash,
            )
        )
        db.commit()
    finally:
        db.close()


def test_map_outage_zones_with_status(client):
    now = datetime.now()
    _seed_outage("гр. Пловдив", "кв. Тракия, ул. „Съединение“",
                 now - timedelta(hours=1), now + timedelta(hours=3))
    _seed_outage("гр. Асеновград", "ул. „Васил Левски“",
                 now + timedelta(days=1), now + timedelta(days=1, hours=4))

    data = client.get("/map").json()
    assert len(data["outages"]) == 2
    by_city = {o["city"]: o for o in data["outages"]}
    active = by_city["гр. Пловдив"]
    assert active["status"] == "active"
    assert active["radius_m"] == 1600  # Тракия quarter zone, not whole city
    assert by_city["гр. Асеновград"]["status"] == "upcoming"
    assert all(o["lat"] and o["lng"] for o in data["outages"])


def test_map_skips_unlocatable_outage(client):
    now = datetime.now()
    _seed_outage("гр. Лондон", "Baker Street", now, now + timedelta(hours=2))
    assert client.get("/map").json()["outages"] == []


def test_gps_report_infers_city_and_coarsens_coords(client):
    r = client.post("/report", json={"lat": 42.1440001, "lng": 24.7730001})
    assert r.status_code == 201
    body = r.json()
    assert body["city"] == "Пловдив"
    assert body["area"] == "Тракия"

    rep = client.get("/map").json()["reports"][0]
    assert rep["location_source"] == "gps"
    assert rep["lat"] == 42.144  # rounded to ~100 m
    assert rep["lng"] == 24.773
    assert rep["minutes_ago"] == 0


def test_report_without_city_or_coords_rejected(client):
    r = client.post("/report", json={"area": "Тракия"})
    assert r.status_code == 422


def test_area_only_report_appears_at_centroid(client):
    r = client.post("/report", json={"city": "Пловдив", "area": "Кючук Париж"})
    assert r.status_code == 201
    rep = client.get("/map").json()["reports"][0]
    assert rep["location_source"] == "area"
    assert (round(rep["lat"], 4), round(rep["lng"], 4)) == (42.1268, 24.7326)


def test_reports_below_threshold_stay_points(client):
    for i in range(4):  # < threshold (5)
        _seed_report(42.140 + i * 0.0004, 24.770)
    data = client.get("/map").json()
    assert data["report_zones"] == []
    assert len(data["reports"]) == 4


def test_reports_cluster_into_zone_at_threshold(client):
    for i in range(5):  # >= threshold, all within ~180 m
        _seed_report(42.140 + i * 0.0004, 24.770)
    data = client.get("/map").json()
    assert len(data["report_zones"]) == 1
    assert data["report_zones"][0]["count"] == 5
    assert data["reports"] == []  # no loose points once clustered


def test_own_report_stays_individual_amid_cluster(client):
    for i in range(5):
        _seed_report(42.140 + i * 0.0004, 24.770)
    _seed_report(42.1402, 24.7701, client_hash=hash_token("me"))
    data = client.get("/map", params={"client_id": "me"}).json()
    assert len(data["report_zones"]) == 1  # the 5 others
    assert len(data["reports"]) == 1  # my own report is never swallowed
    assert data["reports"][0]["mine"] is True


def test_report_returns_id_and_delete_requires_owner(client):
    r = client.post("/report", json={"lat": 42.144, "lng": 24.773, "client_id": "A"})
    assert r.status_code == 201
    rid = r.json()["id"]
    assert rid is not None

    # A different browser cannot delete it.
    assert client.delete(f"/report/{rid}", params={"client_id": "B"}).status_code == 404
    assert len(client.get("/map").json()["reports"]) == 1

    # The owner can.
    assert client.delete(f"/report/{rid}", params={"client_id": "A"}).status_code == 200
    assert client.get("/map").json()["reports"] == []


def _seed_geocoded_outage(city, area_text, start, end, geo_points):
    import json as _json
    db = SessionLocal()
    try:
        db.add(
            PlannedOutage(
                provider="evn", city=city, area_text=area_text,
                start_time=start, end_time=end, reason=None, source_url=None,
                geo_points=_json.dumps(geo_points), geo_kind="streets",
            )
        )
        db.commit()
    finally:
        db.close()


def test_map_outage_with_geocoded_streets_returns_points(client):
    from datetime import datetime, timedelta
    now = datetime.now()
    pts = [[42.6399, 24.8138], [42.6412, 24.8021]]
    _seed_geocoded_outage("гр. Карлово", "БУЛ. ОСВОБОЖДЕНИЕ; УЛ. ХАН АСПАРУХ",
                          now + timedelta(days=2), now + timedelta(days=2, hours=8),
                          pts)
    data = client.get("/map").json()
    o = next(x for x in data["outages"] if x["city"] == "гр. Карлово")
    assert o["points"] == pts
    assert o["point_radius_m"] == 150
    # centroid of the two street points, not the gazetteer town centre
    assert abs(o["lat"] - 42.64055) < 1e-4
    assert o["radius_m"] == 300


def test_map_geocoded_outage_outside_gazetteer_still_appears(client):
    from datetime import datetime, timedelta
    now = datetime.now()
    _seed_geocoded_outage("с. Никое Село", "УЛ. ЕДНА", now, now + timedelta(hours=2),
                          [[41.99, 25.01]])
    data = client.get("/map").json()
    assert any(x["city"] == "с. Никое Село" for x in data["outages"])


def test_map_empty_geo_points_falls_back_to_gazetteer(client):
    from datetime import datetime, timedelta
    now = datetime.now()
    _seed_geocoded_outage("гр. Карлово", "ТП 3", now, now + timedelta(hours=2), [])
    data = client.get("/map").json()
    o = next(x for x in data["outages"] if x["area_text"] == "ТП 3")
    assert o["points"] is None
    assert o["radius_m"] == 2500  # whole-town gazetteer circle


def _seed_geo(city, area_text, start, end, geo_points, geo_kind):
    import json as _json
    db = SessionLocal()
    try:
        db.add(PlannedOutage(
            provider="evn", city=city, area_text=area_text,
            start_time=start, end_time=end, reason=None, source_url=None,
            geo_points=_json.dumps(geo_points), geo_kind=geo_kind,
        ))
        db.commit()
    finally:
        db.close()


def test_map_settlement_geocode_draws_village_circle(client):
    from datetime import datetime, timedelta
    now = datetime.now()
    _seed_geo("с. Ягодово", "ТП 5 Ягодово", now, now + timedelta(hours=3),
              [[42.11, 24.70]], "settlement")
    data = client.get("/map").json()
    o = next(x for x in data["outages"] if x["city"] == "с. Ягодово")
    assert o["points"] == [[42.11, 24.70]]
    assert o["point_radius_m"] == 800
    assert abs(o["lat"] - 42.11) < 1e-6


def test_map_quarter_beats_settlement_fallback(client):
    # Plovdiv with a known quarter but geo_kind=settlement -> the кв. Тракия
    # gazetteer zone must win (no regression to a whole-city settlement blob).
    from datetime import datetime, timedelta
    now = datetime.now()
    _seed_geo("гр. Пловдив", "кв. Тракия", now, now + timedelta(hours=2),
              [[42.1354, 24.7453]], "settlement")
    data = client.get("/map").json()
    o = next(x for x in data["outages"] if x["area_text"] == "кв. Тракия")
    assert o["radius_m"] == 1600  # Тракия quarter zone
    assert o["points"] is None    # settlement fallback not used


def test_map_includes_water_utility(client):
    from datetime import datetime, timedelta
    import json as _json
    now = datetime.now()
    db = SessionLocal()
    try:
        db.add(PlannedOutage(
            provider="vik_plovdiv", utility="water", city="гр. Пловдив",
            area_text="ул. Рая", start_time=now, end_time=now + timedelta(hours=3),
            reason=None, source_url="src",
            geo_points=_json.dumps([[42.14, 24.75]]), geo_kind="streets",
        ))
        db.commit()
    finally:
        db.close()
    data = client.get("/map").json()
    w = next(o for o in data["outages"] if o["provider"] == "vik_plovdiv")
    assert w["utility"] == "water"


def test_map_marks_whole_city_fallback_approximate(client):
    from datetime import datetime, timedelta
    now = datetime.now()
    # No street/quarter match -> whole-city fallback -> approximate.
    _seed_outage("гр. Пловдив", "ТП КОС Патарник", now, now + timedelta(hours=2))
    # A known district resolves precisely -> not approximate.
    _seed_outage("гр. Пловдив", "кв. Район Запад, БКТП Х",
                 now, now + timedelta(hours=2))
    outs = {o["area_text"]: o for o in client.get("/map").json()["outages"]}
    assert outs["ТП КОС Патарник"]["approximate"] is True
    assert outs["ТП КОС Патарник"]["radius_m"] == 5000
    assert outs["кв. Район Запад, БКТП Х"]["approximate"] is False
    assert outs["кв. Район Запад, БКТП Х"]["radius_m"] == 2000
