# Геокодиране на населеното място (fallback за ТП/села без улици)

**Дата:** 2026-07-13 · **Статус:** одобрен от Boris (чат, „Геокодирай селото")

## Контекст / защо

Проверени външни източници за ТП локации (13.07): data.egov.bg има само
регистъра на КЕВР (без координати); OSM/Wikimapia не картират малките ТП и —
решаващо — **не носят вътрешния идентификатор на EVN** (`ТП 5 Ягодово`), затова
обявление↔карта по име е невъзможно. Per-ТП точност може да даде само
crowd-learning (backlog).

Наблюдение: 146 от 175 ТП-обявления са за **едно** населено място (`ТП 5 Ягодово`
= с. Ягодово). Тест на 5 такива села в Nominatim → всичките се връщат чисто като
`village`. Значи можем да геокодираме самото село и да рисуваме кръг на негово
ниво — по-добре от нищо, и без crowd данни.

## Решение

1. **`geocode.py`**
   - `geocode_settlement(db, city) -> (lat,lng)|None` — Nominatim structured
     (`city=<без 'с./гр.'>`, `country=България`, `featuretype=settlement`);
     приема резултат с `class == "place"`. Кешира се в същата `geocode_cache`
     таблица под ключ `#settlement#|<norm city>` (вкл. отрицателни; throttle).
   - `resolve_outage_geo(db, area_text, city) -> (points, kind)`:
     улици → `(street_points, "streets")`; иначе село →
     `([settlement], "settlement")`; иначе `([], None)`.
2. **Модел:** нова колона `planned_outages.geo_kind` TEXT
   (`streets`|`settlement`|NULL) до `geo_points`; additive ALTER в `db._migrate`.
   `backfill_geocodes` пише и двете чрез `resolve_outage_geo`.
3. **`/map` приоритет** (за да не се губи кварталната точност на Пловдив):
   1. `geo_kind=="streets"` → малки кръгове 150 м (центроид за lat/lng);
   2. gazetteer `locate()` **квартал** (`place.area` != None) → кварталния кръг;
   3. `geo_kind=="settlement"` → единичен кръг ~800 м на селото;
   4. gazetteer град → градския кръг;
   5. иначе пропусни.
   `point_radius_m` в отговора се извежда от вида (150 vs 800).

## Тестове
- `geocode_settlement`: кеш hit/miss/negative; приема само `class==place`.
- `resolve_outage_geo`: улици печелят; иначе село; иначе празно.
- `/map`: seeded `settlement` запис → един кръг 800 м; кварталът на Пловдив
  надделява над settlement fallback (без регресия).

Версия: 0.5.0 → 0.6.0.
