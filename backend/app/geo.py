"""Built-in gazetteer: approximate centroids for cities/quarters we serve.

Outage announcements carry no geometry (just street text), so map zones are
drawn as circles at the known centroid of the announced city/quarter. This
also lets a GPS-only crowd report infer its nearest place. No external
geocoding service is used (MVP constraint).
"""

import math
from dataclasses import dataclass

from .normalize import normalize_text, strip_type_words


@dataclass(frozen=True)
class Place:
    city: str
    area: str | None  # quarter/neighbourhood; None = whole city
    lat: float
    lng: float
    radius_m: int


PLACES: list[Place] = [
    # Пловдив и квартали
    Place("Пловдив", None, 42.1354, 24.7453, 5000),
    Place("Пловдив", "Тракия", 42.1436, 24.7721, 1600),
    Place("Пловдив", "Кючук Париж", 42.1268, 24.7326, 1200),
    Place("Пловдив", "Център", 42.1421, 24.7492, 1200),
    Place("Пловдив", "Смирненски", 42.1345, 24.7205, 1200),
    Place("Пловдив", "Кършияка", 42.1560, 24.7440, 1500),
    Place("Пловдив", "Изгрев", 42.1500, 24.7760, 1000),
    Place("Пловдив", "Столипиново", 42.1470, 24.7850, 1200),
    Place("Пловдив", "Западен", 42.1380, 24.7180, 1400),
    Place("Пловдив", "Южен", 42.1200, 24.7450, 1500),
    # Administrative districts as phrased in announcements ("кв. Район Запад"):
    # district-level zones so these don't fall back to the whole-city circle.
    # Centroids from OSM/Nominatim (boundary/administrative).
    Place("Пловдив", "Район Запад", 42.1222, 24.6848, 2000),
    Place("Пловдив", "Район Север", 42.1695, 24.7420, 2000),
    Place("Пловдив", "Район Изток", 42.1508, 24.7853, 2000),
    Place("Пловдив", "Район Централен", 42.1420, 24.7448, 2000),
    Place("Пловдив", "Район Юг", 42.1126, 24.7331, 2000),
    # Околни населени места (ЕР Юг)
    Place("Асеновград", None, 42.0116, 24.8746, 3000),
    Place("Марково", None, 42.0770, 24.7000, 1500),
    Place("Тополово", None, 41.9663, 25.0333, 1500),
    Place("Куклен", None, 42.0330, 24.7830, 1500),
    Place("Първомай", None, 42.0990, 25.2200, 2500),
    Place("Раковски", None, 42.2960, 24.9660, 2500),
    Place("Хисаря", None, 42.5010, 24.7060, 2000),
    Place("Карлово", None, 42.6440, 24.8070, 2500),
    Place("Стара Загора", None, 42.4258, 25.6345, 5000),
    Place("Бургас", None, 42.5048, 27.4626, 6000),
    Place("Пазарджик", None, 42.1928, 24.3336, 4000),
    Place("Хасково", None, 41.9340, 25.5550, 4000),
    Place("Смолян", None, 41.5770, 24.7010, 3000),
    Place("Кърджали", None, 41.6340, 25.3780, 3000),
    Place("Сливен", None, 42.6810, 26.3220, 4000),
    Place("Ямбол", None, 42.4840, 26.5100, 4000),
]


def _key(text: str | None) -> str:
    return strip_type_words(normalize_text(text or ""))


def locate(city: str, area: str | None = None) -> Place | None:
    """Best gazetteer match: quarter-level when the area text mentions a
    known quarter, otherwise city-level."""
    city_key = _key(city)
    if not city_key:
        return None
    city_places = [p for p in PLACES if _key(p.city) == city_key]
    if not city_places:
        return None
    if area:
        area_norm = normalize_text(area)
        for p in city_places:
            if p.area and _key(p.area) in area_norm:
                return p
    return next((p for p in city_places if p.area is None), city_places[0])


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_place(lat: float, lng: float) -> Place | None:
    """Closest known place; prefers a quarter when inside its radius."""
    best, best_d = None, float("inf")
    for p in PLACES:
        d = haversine_m(lat, lng, p.lat, p.lng)
        # Quarter centroids are dense in a city; weight them slightly so a
        # point inside a quarter picks the quarter over the city centroid.
        if p.area is not None and d <= p.radius_m:
            d *= 0.5
        if d < best_d:
            best, best_d = p, d
    return best


def round_coord(value: float) -> float:
    """Coarsen GPS to ~100 m so raw home locations are never stored."""
    return round(value, 3)


def cluster_points(
    points: list[tuple[float, float, int]], radius_m: float
) -> list[list[tuple[float, float, int]]]:
    """Greedy proximity clustering. Each point is ``(lat, lng, index)``; a point
    joins the first existing cluster whose centroid is within ``radius_m``, else
    it starts a new cluster. Returns the clusters (lists of the input tuples)."""
    clusters: list[list[tuple[float, float, int]]] = []
    centroids: list[tuple[float, float]] = []
    for lat, lng, idx in points:
        placed = False
        for c, (clat, clng) in enumerate(centroids):
            if haversine_m(lat, lng, clat, clng) <= radius_m:
                clusters[c].append((lat, lng, idx))
                n = len(clusters[c])
                centroids[c] = (
                    clat + (lat - clat) / n,
                    clng + (lng - clng) / n,
                )
                placed = True
                break
        if not placed:
            clusters.append([(lat, lng, idx)])
            centroids.append((lat, lng))
    return clusters
