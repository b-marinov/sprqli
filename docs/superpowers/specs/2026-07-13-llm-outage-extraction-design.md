# LLM-based planned-outage extraction (Ollama)

**Date:** 2026-07-13
**Status:** Design — awaiting approval
**Author:** Backend (pair session with Boris)

## Problem

The EVN (ЕР Юг) planned-outage data lives in 9 legacy region pages
(`abschaltung{1..9}.asp`, windows-1251) embedded via an iframe on
`https://www.elyug.bg/Customers/Planned_shutdowns.aspx`. Each page is a run of
labelled field groups (`Област` / `КЕЦ` / `Адрес(и)` / `Срок…` / `Дата(и)…`).

The **`Адрес(и)` value is free-form Bulgarian prose**, not structured data. Two
real examples from the live page:

> ПОРАДИ ИЗВЪРШВАНЕ НА КАСТРЕНЕ НА ДЪРВЕТА ПО В.Л.Н.Н. … ОТ 13.07.2026Г. ДО
> 17.07.2026Г. ОТ 08:00Ч. ДО 17:00Ч. САМО В РАБОТНИ ДНИ. С. ТОПОЛОВО, ОБЛ. ПЛОВДИВ

> ПОРАДИ ПОДМЯНА НА ТРАНСФОРМАТОР … НА 14.07.2026Г. ОТ 08:30Ч. ДО 17:00Ч. ЩЕ
> БЪДАТ … ЗАХРАНВАЩИ СЕ ОТ ТП 5 ЯГОДОВО, ВИВАКОМ БЪЛГАРИЯ ЕАД, РПК НАРКООП, … (15+ company names)

The current regex extractor (`scraper/elyug_map.py::_entry_to_records`) pulls the
settlement with anchors like `с. X, обл. Y`. That works for example 1
(→ `с. Тополово`) but **fails on example 2**: the affected place appears only as
`ТП 5 ЯГОДОВО` mid-sentence, buried in a customer list, with no `с./гр.` prefix
and no `, обл.` anchor. The record then falls back to the province (`Пловдив`)
and the real location (`Ягодово`) is lost — and the whole prose blob, including
the reason and the company list, is stored as `area_text`, which is the field
street/village matching runs against. Garbage in → bad matches.

**This is a language-understanding problem, not a pattern problem.** An LLM that
reads Bulgarian prose is the right tool. Ollama runs locally on the dev host
(RTX 5070 Ti, 16 GB VRAM), so inference is free and stays on-machine.

### Not the cause (ruled out during investigation)

- The parser itself is not broken: run against a freshly-fetched
  `abschaltung4.asp`, the existing regex produced 23 records with correct dates.
- `SCRAPE_ENABLED=false` (default) means the scheduler never runs — a separate,
  known config gate. This spec assumes scraping is enabled.
- `Planned_shutdowns.aspx` is a CMS wrapper with no outage text; the data is in
  the `abschaltung*.asp` pages. Not in scope to change.

## Goals

- Extract clean, structured outage records from the free-form `Адрес(и)` prose,
  correctly identifying the affected **settlement** even when embedded
  mid-sentence, and separating it from reason text and customer-name lists.
- Keep the deterministic parts of the pipeline that already work.
- Model- and endpoint-configurable; no hard-coded host or model.

## Non-goals

- Changing which URLs are scraped, or the `SCRAPE_ENABLED` gate.
- Geocoding / map geometry (unchanged; gazetteer still drives map zones).
- Cloud/hosted LLMs. Local Ollama only.

## Approach

**Division of labour — LLM does language, code does structure and arithmetic.**

Kept deterministic (no change):
- `_group_entries` — splits a region page into per-entry field groups. Reliable.
- `_expand` — turns a date range + `working_days_only` into one record per day,
  skipping weekends. LLMs are unreliable at calendar math, so this stays in code.
- `_to_text` — HTML → text (with one fix: decompose `<script>`/`<style>` first so
  leaked classic-ASP source, e.g. `Recordset1.Fields.Item(...)`, never reaches
  the model or the data).

Replaced by the LLM (regex address-understanding deleted):
- `_entry_to_records`’s regex guts and the helpers `_extract_city`,
  `_extract_area_text`, `_extract_reason`, `_extract_times`, `_extract_dates`
  and their module-level regexes (`_SETTLEMENT_RE`, `_SETTLEMENT_FALLBACK_RE`,
  `_TIME_RE`, `_DATE_RE`, `_REASON_CUT_RES`, `_TRAILING_TYPE_WORDS`,
  `_WORKING_DAYS_RE`). The LLM is the **only** extraction path; there is **no
  regex fallback**.

### New module: `scraper/llm_extract.py`

Single public function:

```python
def extract_outages(
    address_blob: str,
    region: str | None,
    source_url: str | None,
) -> list[PlannedOutageRecord]:
    ...
```

Responsibilities:
1. Build the prompt (Bulgarian system prompt — see below).
2. Call Ollama `/api/chat` with `format` set to a **JSON schema** (Ollama
   structured outputs) so the model must return schema-valid JSON, and
   `stream: false`, `options: {temperature: 0}` for determinism.
3. Validate the JSON; for each outage object, run `_expand()` on
   `(date_from, date_to, time_from, time_to, working_days_only)` and emit one
   `PlannedOutageRecord` per day.
4. On timeout / connection error / invalid-after-one-retry JSON → **skip this
   entry**: return `[]` and log a warning with the region and a blob excerpt.

### LLM output schema (per blob → possibly several outages)

```json
{
  "outages": [
    {
      "settlement": "с. Ягодово",
      "area": "ТП 5 Ягодово",
      "reason": "подмяна на трансформатор",
      "date_from": "2026-07-14",
      "date_to": "2026-07-14",
      "time_from": "08:30",
      "time_to": "17:00",
      "working_days_only": false
    }
  ]
}
```

- `settlement` — normalized `с./гр. Name`; the affected town/village. Maps to
  `PlannedOutageRecord.city`.
- `area` — affected streets / substation / neighbourhood (what matching uses).
  Excludes the customer-name list and the reason. Maps to
  `PlannedOutageRecord.area_text`.
- Dates as `YYYY-MM-DD`, times as `HH:MM` (24h). Single-day = `date_from ==
  date_to`. `working_days_only` boolean.
- The model maps each outage to `PlannedOutageRecord` with `region`/`kec` carried
  from the entry’s other fields, `raw_text` = the original blob, `source_url` =
  the public `Planned_shutdowns.aspx` URL.

### Prompt intent (system message)

- "You extract planned power-outage records from Bulgarian EVN announcements."
- Rules: return the affected settlement even when written as `ТП N NAME`
  mid-sentence; **ignore lists of company/customer names** (`… ЕАД`, `… ООД`,
  `… ЕООД`); put streets/substations in `area`, cause in `reason`; do not invent
  dates — copy them from the text; leave a field null if genuinely absent.
- Few-shot: the two real blobs above with their correct structured output, used
  as the extraction fixtures.

### Integration

`parse_map_outages` keeps its shape: `_to_text` → `_group_entries` → per entry
call `llm_extract.extract_outages(entry["address"], region=entry.get("region"),
source_url=…)` instead of the deleted `_entry_to_records`. De-dup across entries
by `(city, area_text, start_time)` as today.

### Config (`app/config.py`, `.env.example`, compose)

| Var | Default | Meaning |
|---|---|---|
| `OLLAMA_URL` | `http://host.docker.internal:11434` | Ollama endpoint (host from container) |
| `OLLAMA_MODEL` | `qwen3.5:9b-q8_0` | Extraction model |
| `LLM_EXTRACT_TIMEOUT_S` | `60` | Per-call timeout |

`docker-compose.yml`: add `extra_hosts: ["host.docker.internal:host-gateway"]`
to the backend service so the container reaches host Ollama on any Docker engine.

## Resilience & the accepted tradeoff

Chosen behaviour: **skip the entry** on any LLM failure, **no regex fallback**.
Consequence, stated plainly: **if Ollama is unreachable, a scrape produces zero
outage records.** To keep this from being a silent failure:

- Each skipped entry logs `WARNING` with region + blob excerpt + cause.
- `scrape_job` logs a per-run summary: entries seen, records produced, entries
  skipped. A run that skips everything is loud in the logs.
- JSON-schema `format` on the call makes malformed output rare; one retry
  absorbs transient blips before skipping.

## Consequences elsewhere

- **Manual ingestion** (`python -m scraper.ingest`) routes through
  `parse_map_outages`, so it now also requires Ollama. This is the documented
  "legal fallback" path in the README — note the new dependency there.
- **Latency:** ~19 entries × 9 regions ≈ ~170 calls/scrape; ~2–5 s each on the
  5070 Ti → ~10–15 min/full scrape. Fine at the 120-min interval. Sequential to
  start; batching/concurrency is a future optimization, out of scope here.

## Open decision (please confirm on review)

- **`evn.py` sentence parser** (`ANNOUNCEMENT_RE`) handles a *different*, clean
  sentence format and has passing tests. This spec leaves it **unchanged** and
  scopes the LLM replacement to the map/label prose path (the live failing
  source). If you want a single LLM path for both formats, say so and I’ll fold
  it in (it will delete `evn.py`’s regex and its tests).

## Testing

- **Unit (CI, no Ollama):** monkeypatch the Ollama HTTP call to return fixed
  JSON; assert mapping + `_expand()` (multi-day range, weekend skip on
  `working_days_only`) produce the right `PlannedOutageRecord`s.
- **Schema-failure unit:** malformed / unreachable response → `extract_outages`
  returns `[]` and logs; `scrape_job` summary reflects the skip.
- **Integration (skipped if `:11434` down):** feed the two real blobs to live
  Ollama; assert `settlement` extracts `Тополово` and `Ягодово` (not the
  province, not a company name). The two blobs live as fixtures under
  `backend/tests/fixtures/`.

## Rollout

1. Land module + config + tests with `evn.py` untouched.
2. Pull the model on the host (`ollama pull qwen3.5:9b-q8_0`), enable scraping
   (`SCRAPE_ENABLED=true`) in a local run, verify records land in SQLite and the
   map shows real zones.
