"""Static lookup: which grid operator (ЕРП) serves which region.

Used by GET /providers and, later, to route a check to the right scraper.
MVP scrapes only EVN (ЕР Юг); the other two are listed as metadata.
"""

from .normalize import normalize_text, strip_type_words

PROVIDERS = [
    {
        "id": "evn",
        "name": "Електроразпределение Юг (EVN)",
        "planned_outages_url": "https://www.elyug.bg/Customers/Planned_shutdowns.aspx",
        "regions": [
            "Пловдив", "Стара Загора", "Бургас", "Пазарджик", "Хасково",
            "Сливен", "Ямбол", "Кърджали", "Смолян",
        ],
        "implemented": True,
    },
    {
        "id": "electrohold",
        "name": "Електрохолд (Запад)",
        "planned_outages_url": "https://info.electrohold.bg/webint/vok/avplan.php",
        "regions": [
            "София", "Перник", "Кюстендил", "Благоевград", "Враца",
            "Монтана", "Видин", "Плевен", "Ловеч",
        ],
        "implemented": False,
    },
    {
        "id": "energo_pro",
        "name": "Енерго-Про (Север)",
        "planned_outages_url": "https://www.erpsever.bg/bg/prekysvaniya",
        "regions": [
            "Варна", "Русе", "Велико Търново", "Добрич", "Шумен",
            "Разград", "Силистра", "Търговище", "Габрово",
        ],
        "implemented": False,
    },
    {
        "id": "vik_plovdiv",
        "name": "ВиК Пловдив (вода)",
        "planned_outages_url": "https://www.vik.bg/maintenance/",
        "regions": ["Пловдив"],
        "utility": "water",
        "implemented": True,
    },
]


def provider_for_city(city: str) -> dict | None:
    key = strip_type_words(normalize_text(city))
    for provider in PROVIDERS:
        for region in provider["regions"]:
            if normalize_text(region) == key:
                return provider
    return None
