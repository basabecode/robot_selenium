from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from .cache import CityCache
from .config import settings
from .network import ProxyRotator

logger = logging.getLogger(__name__)

_ENDPOINT_TEMPLATE = "https://{lang}.wikipedia.org/w/api.php"
_METADATA_PARAMS: Dict[str, Any] = {
    "action": "query",
    "format": "json",
    "prop": "info|pageprops|revisions",
    "inprop": "url",
    "rvprop": "ids|timestamp|contentmodel",
    "rvslots": "main",
    "rvlimit": 1,
    "redirects": 1,
}
_SEARCH_PARAMS: Dict[str, Any] = {
    "action": "query",
    "format": "json",
    "list": "search",
    "srnamespace": 0,
    "srlimit": 1,
}


@dataclass(slots=True)
class PageMetadata:
    title: str
    url: str
    page_id: int | None
    rev_id: int | None
    last_modified: str | None
    wikidata_id: str | None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class WikipediaClient:
    def __init__(self, lang: str = "es") -> None:
        self.lang = lang
        self.timeout = settings.timeout_seconds
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": settings.user_agent})
        self.proxy_rotator = ProxyRotator(settings.proxies, settings.proxy_failure_threshold) if settings.proxies else None
        self.cache = CityCache(settings.cache_path, settings.cache_ttl_hours)

    def get_page_metadata(self, city: str) -> Optional[PageMetadata]:
        nombre = city.strip()
        if not nombre:
            return None
        candidates = [nombre]
        if "Colombia" not in nombre:
            candidates.append(f"{nombre}, Colombia")
        # Normalizar prefijos comunes
        normalized = nombre
        prefixes = ["Ciudad de ", "Municipio de ", "Distrito de ", "Villa de "]
        for prefix in prefixes:
            if nombre.lower().startswith(prefix.lower()):
                normalized = nombre[len(prefix):].strip()
                candidates.append(normalized)
                if "Colombia" not in normalized:
                    candidates.append(f"{normalized}, Colombia")
                break
        for candidate in candidates:
            payload = self._request_api({**_METADATA_PARAMS, "titles": candidate})
            metadata = self._extract_metadata(payload)
            if metadata:
                return metadata
        search_payload = self._request_api({**_SEARCH_PARAMS, "srsearch": f"{normalized} Colombia"})
        if not search_payload:
            return None
        search_results = search_payload.get("query", {}).get("search", [])
        if not search_results:
            return None
        pageid = search_results[0].get("pageid")
        if not pageid:
            return None
        metadata_payload = self._request_api({**_METADATA_PARAMS, "pageids": pageid})
        return self._extract_metadata(metadata_payload)

    def fetch_html(self, metadata: PageMetadata, city: str) -> Tuple[Optional[str], Dict[str, Any]]:
        cached = self.cache.get(city, rev_id=metadata.rev_id) or {}
        if cached.get("html"):
            return cached["html"], cached

        response = self._request_http(metadata.url)
        if not response:
            return None, cached
        html = response.text
        cached.setdefault("metadata", metadata.to_dict())
        cached["html"] = html
        self.cache.set(
            city,
            cached,
            page_id=metadata.page_id,
            rev_id=metadata.rev_id,
            url=metadata.url,
        )
        return html, cached

    def get_extract(self, title: str) -> Optional[str]:
        params = {
            "action": "query",
            "format": "json",
            "prop": "extracts",
            "exintro": True,
            "explaintext": True,
            "titles": title
        }
        payload = self._request_api(params)
        if not payload:
            return None
        pages = payload.get("query", {}).get("pages", {})
        for page in pages.values():
            if page.get("missing"):
                continue
            extract = page.get("extract")
            if extract:
                return extract
        return None

    def get_section_text(
        self,
        city: str,
        metadata: PageMetadata,
        aliases: list[str],
        *,
        payload: Dict[str, Any] | None = None,
        max_chars: int = 1800,
    ) -> Optional[str]:
        if not aliases:
            return None
        data = payload if payload is not None else self.cache.get(city, rev_id=metadata.rev_id) or {}
        sections_cache: Dict[str, str] = data.setdefault("sections", {})
        for alias in aliases:
            existing = sections_cache.get(alias.casefold())
            if existing:
                return existing
        text = self._fetch_section_text(metadata.page_id, aliases, max_chars=max_chars)
        if text:
            for alias in aliases:
                sections_cache[alias.casefold()] = text
            data.setdefault("metadata", metadata.to_dict())
            if payload is None:
                payload = data
            self.cache.set(
                city,
                data,
                page_id=metadata.page_id,
                rev_id=metadata.rev_id,
                url=metadata.url,
            )
        return text

    def _fetch_section_text(
        self,
        page_id: int | None,
        aliases: list[str],
        *,
        max_chars: int,
    ) -> Optional[str]:
        if not page_id:
            return None
        sections_payload = self._request_api(
            {
                "action": "parse",
                "format": "json",
                "pageid": page_id,
                "prop": "sections",
            }
        )
        sections = (sections_payload or {}).get("parse", {}).get("sections", [])
        normalized = [alias.casefold() for alias in aliases]
        indexes: list[str] = []
        for section in sections:
            line = (section.get("line") or "").casefold()
            if not line:
                continue
            if line in normalized or any(line.startswith(alias) for alias in normalized):
                index = section.get("index")
                if index is not None:
                    indexes.append(str(index))
        for index in indexes:
            text_payload = self._request_api(
                {
                    "action": "parse",
                    "format": "json",
                    "pageid": page_id,
                    "prop": "text",
                    "section": index,
                }
            )
            html = (text_payload or {}).get("parse", {}).get("text", {}).get("*")
            if not html:
                continue
            soup = BeautifulSoup(html, "lxml")
            chunks: list[str] = []
            for element in soup.select("p, ul, ol"):
                text = element.get_text(" ", strip=True)
                if text:
                    chunks.append(text)
                if len(" ".join(chunks)) >= max_chars:
                    break
            if not chunks:
                text = soup.get_text(" ", strip=True)
                if text:
                    chunks.append(text)
            if chunks:
                cleaned = re.sub(r"\s+", " ", " ".join(chunks)).strip()
                if cleaned:
                    return cleaned[:max_chars]
        return None

    def _request_api(self, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        response = self._request_http(_ENDPOINT_TEMPLATE.format(lang=self.lang), params=params)
        if not response:
            return None
        try:
            return response.json()
        except ValueError:
            logger.warning("Respuesta JSON invalida para parametros %s", params)
            return None

    def _request_http(self, url: str, *, params: Dict[str, Any] | None = None) -> Optional[requests.Response]:
        proxies, proxy_id = self._acquire_proxy()
        try:
            response = self.session.get(
                url,
                params=params,
                timeout=self.timeout,
                proxies=proxies,
            )
        except requests.RequestException as exc:
            logger.warning("Fallo HTTP hacia %s: %s", url, exc)
            self._report_proxy(proxy_id, success=False)
            return None
        if response.status_code in (429, 503):
            logger.warning("Respuesta %s desde %s", response.status_code, url)
            self._report_proxy(proxy_id, success=False)
            return None
        if not response.ok:
            logger.debug("Respuesta HTTP %s hacia %s", response.status_code, url)
            self._report_proxy(proxy_id, success=False)
            return None
        self._report_proxy(proxy_id, success=True)
        return response

    def _acquire_proxy(self) -> tuple[Dict[str, str] | None, str | None]:
        if not self.proxy_rotator:
            return None, None
        proxies, proxy_id = self.proxy_rotator.acquire()
        if not proxies and self.proxy_rotator.has_proxies():
            if self.proxy_rotator.active_proxies() == 0:
                logger.debug("Todos los proxies estan en cooldown; usando conexion directa")
        return proxies, proxy_id

    def _report_proxy(self, proxy: str | None, *, success: bool) -> None:
        if not self.proxy_rotator:
            return
        self.proxy_rotator.report(proxy, success)

    @staticmethod
    def _extract_metadata(payload: Optional[Dict[str, Any]]) -> Optional[PageMetadata]:
        if not payload:
            return None
        pages = payload.get("query", {}).get("pages", {})
        for page in pages.values():
            if page.get("missing") or page.get("invalid"):
                continue
            url = page.get("fullurl")
            title = page.get("title", "")
            page_id = page.get("pageid")
            rev_id = None
            last_modified = page.get("touched")
            wikidata_id = (page.get("pageprops") or {}).get("wikibase_item")
            revisions = page.get("revisions") or []
            if revisions:
                rev = revisions[0]
                rev_id = rev.get("revid")
                last_modified = rev.get("timestamp") or last_modified
            if url:
                return PageMetadata(
                    title=title,
                    url=url,
                    page_id=page_id,
                    rev_id=rev_id,
                    last_modified=last_modified,
                    wikidata_id=wikidata_id,
                )
        return None


@lru_cache(maxsize=4)
def _get_client(lang: str) -> WikipediaClient:
    return WikipediaClient(lang=lang)


def wikipedia_api_url(ciudad: str, lang: str = "es") -> Optional[str]:
    metadata = _get_client(lang).get_page_metadata(ciudad)
    return metadata.url if metadata else None
