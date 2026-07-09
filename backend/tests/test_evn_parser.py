from datetime import datetime
from pathlib import Path

from scraper.evn import parse_planned_outages, split_places

FIXTURE = Path(__file__).parent / "fixtures" / "evn_planned.html"


def test_parses_all_announcements_from_fixture():
    records = parse_planned_outages(FIXTURE.read_text(encoding="utf-8"), source_url="fixture")
    assert len(records) == 3

    first = records[0]
    assert first.provider == "evn"
    assert first.city == "гр. Пловдив"
    assert first.start_time == datetime(2026, 7, 10, 9, 0)
    assert first.end_time == datetime(2026, 7, 10, 16, 30)
    assert "кв. Тракия" in first.area_text
    assert "Съединение" in first.area_text
    assert "ремонтни дейности" in first.reason
    assert first.source_url == "fixture"

    second = records[1]
    assert second.city == "гр. Пловдив"
    assert "Иван Вазов" in second.area_text
    assert "Раковски" in second.area_text

    third = records[2]
    assert third.city == "с. Марково"
    assert "Захарна фабрика" in third.area_text
    # Per-block parsing must not swallow the page footer note.
    assert "Информацията" not in third.area_text


def test_area_text_excludes_city():
    records = parse_planned_outages(FIXTURE.read_text(encoding="utf-8"))
    assert all("Пловдив" not in r.area_text for r in records[:2])


def test_split_places_with_dash():
    city, area = split_places("гр. Пловдив – кв. Тракия, ул. „Съединение“ №1-15")
    assert city == "гр. Пловдив"
    assert area == "кв. Тракия, ул. „Съединение“ №1-15"


def test_split_places_without_dash():
    city, area = split_places("с. Марково, ул. Захарна фабрика и прилежащите улици")
    assert city == "с. Марково"
    assert area == "ул. Захарна фабрика и прилежащите улици"


def test_ignores_text_without_announcements():
    html = "<html><body><p>Няма планирани прекъсвания.</p></body></html>"
    assert parse_planned_outages(html) == []


def test_parses_plain_text_for_manual_ingestion():
    text = (
        "На 15.07.2026 г. от 10:00 ч. до 14:00 ч., поради подмяна на кабел, "
        "ще бъде прекъснато електрозахранването в района на: гр. Асеновград – "
        "ул. „Васил Левски“ №10-40."
    )
    records = parse_planned_outages(text)
    assert len(records) == 1
    assert records[0].city == "гр. Асеновград"
    assert records[0].reason == "подмяна на кабел"
