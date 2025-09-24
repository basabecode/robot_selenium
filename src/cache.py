from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class CityCache:
    def __init__(self, path: Path, ttl_hours: float = 48.0) -> None:
        self.path = Path(path)
        self.ttl_seconds = max(0.0, float(ttl_hours) * 3600.0)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS city_cache (
                    city TEXT PRIMARY KEY,
                    page_id INTEGER,
                    rev_id INTEGER,
                    url TEXT,
                    data TEXT NOT NULL,
                    fetched_at REAL NOT NULL
                )
                """
            )
            conn.execute("PRAGMA journal_mode=WAL;")

    def get(self, city: str, *, rev_id: int | None = None) -> Optional[Dict[str, Any]]:
        key = self._normalize(city)
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT page_id, rev_id, url, data, fetched_at FROM city_cache WHERE city = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        page_id, cached_rev, url, data_text, fetched_at = row
        now = time.time()
        is_expired = False
        if self.ttl_seconds:
            age = now - float(fetched_at)
            if age > self.ttl_seconds and (rev_id is None or (cached_rev and cached_rev != rev_id)):
                is_expired = True
        if rev_id is not None and cached_rev not in (None, rev_id):
            is_expired = True
        if is_expired:
            self.delete(city)
            return None
        try:
            payload = json.loads(data_text)
        except json.JSONDecodeError:
            logger.debug("Entrada de cache corrupta para %s", city)
            self.delete(city)
            return None
        if self.ttl_seconds and now - float(fetched_at) > self.ttl_seconds and cached_rev == rev_id:
            self.touch(city)
        return payload

    def set(
        self,
        city: str,
        payload: Dict[str, Any],
        *,
        page_id: int | None = None,
        rev_id: int | None = None,
        url: str | None = None,
    ) -> None:
        key = self._normalize(city)
        if not key:
            return
        blob = json.dumps(payload, ensure_ascii=False)
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO city_cache (city, page_id, rev_id, url, data, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(city) DO UPDATE SET
                    page_id=excluded.page_id,
                    rev_id=excluded.rev_id,
                    url=excluded.url,
                    data=excluded.data,
                    fetched_at=excluded.fetched_at
                """,
                (key, page_id, rev_id, url, blob, now),
            )

    def touch(self, city: str) -> None:
        key = self._normalize(city)
        if not key:
            return
        now = time.time()
        with self._connect() as conn:
            conn.execute("UPDATE city_cache SET fetched_at = ? WHERE city = ?", (now, key))

    def delete(self, city: str) -> None:
        key = self._normalize(city)
        if not key:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM city_cache WHERE city = ?", (key,))

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM city_cache")

    @staticmethod
    def _normalize(value: str) -> str:
        return value.strip().casefold() if value else ""
