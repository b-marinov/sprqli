from app.geo import haversine_m, locate, nearest_place, round_coord


def test_locate_city_level():
    p = locate("Пловдив")
    assert p is not None and p.city == "Пловдив" and p.area is None


def test_locate_quarter_from_area_text():
    p = locate("гр. Пловдив", "кв. Тракия, ул. „Съединение“ №1-15")
    assert p is not None and p.area == "Тракия"


def test_locate_falls_back_to_city_for_unknown_quarter():
    p = locate("Пловдив", "ул. Непозната")
    assert p is not None and p.area is None


def test_locate_unknown_city():
    assert locate("Лондон") is None


def test_nearest_place_prefers_quarter_within_radius():
    # A point inside кв. Тракия
    p = nearest_place(42.1440, 24.7730)
    assert p is not None and p.city == "Пловдив" and p.area == "Тракия"


def test_nearest_place_city_level_for_other_town():
    p = nearest_place(42.0116, 24.8750)
    assert p is not None and p.city == "Асеновград"


def test_round_coord_coarsens_to_100m():
    assert round_coord(42.1436789) == 42.144
    assert round_coord(24.7721234) == 24.772


def test_haversine_sanity():
    # Пловдив център до Тракия ≈ 2-3 км
    d = haversine_m(42.1421, 24.7492, 42.1436, 24.7721)
    assert 1500 < d < 3000
