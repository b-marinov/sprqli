import os
from dataclasses import dataclass, field


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./spira_li.db")
    )
    # Salt for hashing reporter IPs. Set a real secret in production.
    ip_hash_salt: str = field(
        default_factory=lambda: os.environ.get("IP_HASH_SALT", "dev-salt-change-me")
    )
    # Minimum minutes between crowd reports from the same IP.
    report_rate_limit_minutes: int = field(
        default_factory=lambda: int(os.environ.get("REPORT_RATE_LIMIT_MINUTES", "10"))
    )
    # Crowd reports newer than this count as "nearby reports right now".
    report_window_minutes: int = field(
        default_factory=lambda: int(os.environ.get("REPORT_WINDOW_MINUTES", "60"))
    )
    # On the map, this many reports within report_cluster_radius_m collapse from
    # individual points into a single "probable outage" zone.
    report_cluster_threshold: int = field(
        default_factory=lambda: int(os.environ.get("REPORT_CLUSTER_THRESHOLD", "5"))
    )
    report_cluster_radius_m: float = field(
        default_factory=lambda: float(os.environ.get("REPORT_CLUSTER_RADIUS_M", "300"))
    )
    # Scraping is OFF by default: enable only after verifying the provider's
    # robots.txt / terms of use allow automated retrieval (see README, Phase 0).
    scrape_enabled: bool = field(default_factory=lambda: _env_bool("SCRAPE_ENABLED", False))
    scrape_interval_minutes: int = field(
        default_factory=lambda: int(os.environ.get("SCRAPE_INTERVAL_MINUTES", "120"))
    )
    # Public-facing page (shown to users). The scraper actually reads the legacy
    # per-region pages that hang off evn_shutdowns_base_url.
    evn_planned_outages_url: str = field(
        default_factory=lambda: os.environ.get(
            "EVN_PLANNED_OUTAGES_URL",
            "https://www.elyug.bg/Customers/Planned_shutdowns.aspx",
        )
    )
    evn_shutdowns_base_url: str = field(
        default_factory=lambda: os.environ.get(
            "EVN_SHUTDOWNS_BASE_URL",
            "https://www.elyug.bg/oldservices/ec_ep/abschaltung_bg/",
        )
    )
    # Local Ollama used to extract structured records from the free-form address
    # prose. host.docker.internal reaches the host from inside the container.
    ollama_url: str = field(
        default_factory=lambda: os.environ.get(
            "OLLAMA_URL", "http://host.docker.internal:11434"
        )
    )
    ollama_model: str = field(
        default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen3.5:9b-q8_0")
    )
    llm_extract_timeout_s: int = field(
        default_factory=lambda: int(os.environ.get("LLM_EXTRACT_TIMEOUT_S", "60"))
    )


settings = Settings()
