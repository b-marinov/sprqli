"""Manual ingestion fallback (the plan's legal alternative to scraping):
paste the published announcement text and store the parsed records.

Usage:
    python -m scraper.ingest announcement.txt
    cat announcement.txt | python -m scraper.ingest -
"""

import sys

from app.db import SessionLocal, init_db
from app.storage import store_records

from .evn import parse_planned_outages


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    text = sys.stdin.read() if argv[0] == "-" else open(argv[0], encoding="utf-8").read()
    records = parse_planned_outages(text, source_url="manual")
    if not records:
        print("Не са разпознати обявления в текста.", file=sys.stderr)
        return 1
    init_db()
    db = SessionLocal()
    try:
        added = store_records(db, records)
    finally:
        db.close()
    print(f"Разпознати: {len(records)}, добавени нови: {added}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
