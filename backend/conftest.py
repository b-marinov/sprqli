import os
import sys

# Tests run against an in-memory SQLite DB; must be set before app imports.
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("IP_HASH_SALT", "test-salt")
os.environ.setdefault("SCRAPE_ENABLED", "false")

sys.path.insert(0, os.path.dirname(__file__))
