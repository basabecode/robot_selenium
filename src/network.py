from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Tuple

logger = logging.getLogger(__name__)


@dataclass
class _ProxyState:
    failures: int = 0
    disabled_until: float = 0.0


class ProxyRotator:
    """ simplistic proxy rotator with cooldown support. """

    def __init__(self, proxies: Iterable[str], failure_threshold: int = 3, cooldown_seconds: float = 300.0) -> None:
        cleaned = [value.strip() for value in proxies if value and value.strip()]
        self._order = list(dict.fromkeys(cleaned))
        self._states = {proxy: _ProxyState() for proxy in self._order}
        self._failure_threshold = max(1, failure_threshold)
        self._cooldown = max(0.0, cooldown_seconds)
        self._lock = threading.Lock()
        self._cursor = 0

    def acquire(self) -> Tuple[dict[str, str], str] | Tuple[None, None]:
        with self._lock:
            if not self._order:
                return None, None
            now = time.monotonic()
            total = len(self._order)
            for _ in range(total):
                proxy = self._order[self._cursor]
                self._cursor = (self._cursor + 1) % total
                state = self._states.get(proxy)
                if not state:
                    continue
                if state.disabled_until > now:
                    continue
                return {"http": proxy, "https": proxy}, proxy
            return None, None

    def report(self, proxy: str | None, success: bool) -> None:
        if not proxy:
            return
        with self._lock:
            state = self._states.get(proxy)
            if not state:
                return
            if success:
                state.failures = 0
                state.disabled_until = 0.0
                return
            state.failures += 1
            if state.failures >= self._failure_threshold:
                if self._cooldown:
                    state.disabled_until = time.monotonic() + self._cooldown
                    logger.warning("Deshabilitando proxy %s por %.0f segundos", proxy, self._cooldown)
                state.failures = 0

    def remove(self, proxy: str) -> None:
        with self._lock:
            if proxy in self._states:
                self._states.pop(proxy, None)
            if proxy in self._order:
                self._order.remove(proxy)
                if self._order:
                    self._cursor %= len(self._order)
                else:
                    self._cursor = 0

    def active_proxies(self) -> int:
        with self._lock:
            now = time.monotonic()
            return sum(1 for proxy in self._order if self._states.get(proxy) and self._states[proxy].disabled_until <= now)

    def has_proxies(self) -> bool:
        with self._lock:
            return bool(self._order)
