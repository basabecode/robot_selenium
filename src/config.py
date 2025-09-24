
from __future__ import annotations
import random

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final


_default_user_agent: Final[str] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/118.0.0.0 Safari/537.36"
)


@dataclass(slots=True)
class Settings:
    google_url: str = "https://www.google.com/ncr"
    search_template: str = "{ciudad}, Colombia Wikipedia"
    timeout_seconds: float = 20.0
    between_requests: float = 0.6
    headless: bool = True
    download_path: Path = Path("output")
    user_agent: str = _default_user_agent
    PAUSE_SECS_BASE: float = 1.5
    PAUSE_JITTER: float = 1.0
    USER_AGENTS: tuple[str, ...] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:118.0) Gecko/20100101 Firefox/118.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
    )

    def random_pause(self) -> float:
        return self.PAUSE_SECS_BASE + random.uniform(0, self.PAUSE_JITTER)

    def random_user_agent(self) -> str:
        return random.choice(self.USER_AGENTS) if self.USER_AGENTS else self.user_agent
    proxies_file: Path | None = Path("config/proxies.txt")
    proxies: tuple[str, ...] = field(default_factory=tuple)
    proxy_failure_threshold: int = 3
    cache_path: Path = Path("output/cache.sqlite")
    cache_ttl_hours: float = 48.0
    validation_report: Path = Path("output/ciudades_validacion.xlsx")
    backup_dir: Path = Path("output/backups")
    backup_prefix: str = "ciudades_info"
    backup_compress: bool = True

    def __post_init__(self) -> None:
        proxy_candidates: list[str] = []
        env_list = os.getenv("WIKI_PROXIES")
        if env_list:
            for raw in env_list.split(","):
                value = raw.strip()
                if value:
                    proxy_candidates.append(value)
        elif self.proxies_file and self.proxies_file.exists():
            text = self.proxies_file.read_text(encoding="utf-8", errors="ignore")
            for raw in text.splitlines():
                value = raw.strip()
                if value and not value.startswith("#"):
                    proxy_candidates.append(value)
        if proxy_candidates:
            # Preserve order but remove duplicates
            self.proxies = tuple(dict.fromkeys(proxy_candidates))

        env_user_agent = os.getenv("WIKI_USER_AGENT")
        if env_user_agent:
            candidate = env_user_agent.strip()
            if candidate:
                self.user_agent = candidate

        cache_path_env = os.getenv("WIKI_CACHE_PATH")
        if cache_path_env:
            self.cache_path = Path(cache_path_env).expanduser()

        cache_ttl_env = os.getenv("WIKI_CACHE_TTL_HOURS")
        if cache_ttl_env:
            try:
                self.cache_ttl_hours = float(cache_ttl_env)
            except ValueError:
                pass

        backup_dir_env = os.getenv("WIKI_BACKUP_DIR")
        if backup_dir_env:
            self.backup_dir = Path(backup_dir_env).expanduser()


settings = Settings()
