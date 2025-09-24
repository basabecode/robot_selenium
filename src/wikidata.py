from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import requests

from .config import settings
from .network import ProxyRotator

logger = logging.getLogger(__name__)


class WikidataClient:
    _ENDPOINT = "https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": settings.user_agent})
        self.timeout = settings.timeout_seconds
        self.proxy_rotator = ProxyRotator(settings.proxies, settings.proxy_failure_threshold) if settings.proxies else None

    def _acquire_proxy(self) -> tuple[Dict[str, str] | None, str | None]:
        if not self.proxy_rotator:
            return None, None
        return self.proxy_rotator.acquire()

    def _report_proxy(self, proxy: str | None, success: bool) -> None:
        if not self.proxy_rotator:
            return
        self.proxy_rotator.report(proxy, success)

    def _request_entity(self, qid: str) -> Optional[Dict[str, Any]]:
        proxies, proxy_id = self._acquire_proxy()
        try:
            resp = self.session.get(
                self._ENDPOINT.format(qid=qid),
                timeout=self.timeout,
                proxies=proxies,
            )
        except requests.RequestException as exc:
            logger.warning("Fallo HTTP hacia Wikidata %s: %s", qid, exc)
            self._report_proxy(proxy_id, success=False)
            return None
        if resp.status_code in (429, 503):
            logger.warning("Respuesta %s consultando Wikidata para %s", resp.status_code, qid)
            self._report_proxy(proxy_id, success=False)
            return None
        if not resp.ok:
            logger.debug("Respuesta %s consultando Wikidata para %s", resp.status_code, qid)
            self._report_proxy(proxy_id, success=False)
            return None
        self._report_proxy(proxy_id, success=True)
        try:
            payload = resp.json()
        except ValueError:
            logger.warning("Respuesta JSON invalida desde Wikidata para %s", qid)
            return None
        return payload

    def get_city_data(self, qid: Optional[str]) -> Dict[str, str]:
        if not qid:
            return {}
        payload = self._request_entity(qid)
        if not payload:
            return {}
        entity = payload.get("entities", {}).get(qid)
        if not entity:
            return {}
        claims = entity.get("claims", {})
        data: Dict[str, str] = {}

        def set_if_missing(key: str, value: Optional[str]) -> None:
            if value and key not in data:
                data[key] = value

        set_if_missing("poblacion", self._extract_population(claims.get("P1082")))
        set_if_missing("superficie", self._extract_area(claims.get("P2046")))
        set_if_missing("altitud", self._extract_altitude(claims.get("P2044")))
        set_if_missing("coordenadas", self._extract_coordinates(claims.get("P625")))
        set_if_missing("gentilicio", self._extract_gentilicio(claims.get("P1549")))
        set_if_missing("pib", self._extract_gdp(claims.get("P2131")))
        return data

    def get_description(self, qid: str, lang: str = "es") -> Optional[str]:
        params = {
            "action": "wbgetentities",
            "format": "json",
            "ids": qid,
            "props": "descriptions",
            "languages": lang
        }
        proxies, proxy_id = self._acquire_proxy()
        try:
            resp = self.session.get(
                "https://www.wikidata.org/w/api.php",
                params=params,
                timeout=self.timeout,
                proxies=proxies,
            )
        except requests.RequestException as exc:
            logger.warning("Fallo HTTP hacia Wikidata API para descripción %s: %s", qid, exc)
            self._report_proxy(proxy_id, success=False)
            return None
        if not resp.ok:
            logger.debug("Respuesta %s consultando Wikidata descripción para %s", resp.status_code, qid)
            self._report_proxy(proxy_id, success=False)
            return None
        self._report_proxy(proxy_id, success=True)
        try:
            data = resp.json()
        except ValueError:
            logger.warning("Respuesta JSON inválida desde Wikidata para descripción %s", qid)
            return None
        entities = data.get("entities", {})
        entity = entities.get(qid)
        if not entity:
            return None
        descriptions = entity.get("descriptions", {})
        desc = descriptions.get(lang, {}).get("value")
        return desc

    @staticmethod
    def _select_claim(claims: Optional[list[dict]]) -> Optional[dict]:
        if not claims:
            return None
        preferred = [claim for claim in claims if claim.get("rank") == "preferred"]
        candidates = preferred or claims
        def claim_time(claim: dict) -> str:
            qualifiers = claim.get("qualifiers", {}).get("P585")
            if qualifiers:
                dv = qualifiers[0].get("datavalue") or {}
                value = dv.get("value") or {}
                return value.get("time") or ""
            mainsnak = claim.get("mainsnak", {})
            dv = mainsnak.get("datavalue") or {}
            value = dv.get("value") or {}
            return value.get("time") or ""
        return sorted(candidates, key=claim_time, reverse=True)[0]

    def _extract_quantity(self, claims: Optional[list[dict]], unit_map: Optional[Dict[str, float]] = None) -> Optional[str]:
        claim = self._select_claim(claims)
        if not claim:
            return None
        mainsnak = claim.get("mainsnak", {})
        datavalue = mainsnak.get("datavalue") or {}
        value = datavalue.get("value")
        if not isinstance(value, dict):
            return None
        amount = value.get("amount")
        if amount is None:
            return None
        try:
            number = float(amount)
        except (TypeError, ValueError):
            return None
        unit = value.get("unit") or ""
        if unit_map and unit:
            for unit_suffix, factor in unit_map.items():
                if unit.endswith(unit_suffix):
                    number *= factor
                    break
        formatted = f"{number:.3f}".rstrip("0").rstrip(".")
        return formatted

    def _extract_population(self, claims: Optional[list[dict]]) -> Optional[str]:
        value = self._extract_quantity(claims)
        if value:
            try:
                number = float(value)
                return str(int(round(number)))
            except ValueError:
                return value
        return None

    def _extract_area(self, claims: Optional[list[dict]]) -> Optional[str]:
        unit_map = {
            "Q712226": 1.0,      # square kilometre
            "Q25343": 1e-6,      # square metre
        }
        value = self._extract_quantity(claims, unit_map=unit_map)
        return value

    def _extract_altitude(self, claims: Optional[list[dict]]) -> Optional[str]:
        unit_map = {
            "Q11573": 1.0,   # metre
        }
        value = self._extract_quantity(claims, unit_map=unit_map)
        return value

    def _extract_coordinates(self, claims: Optional[list[dict]]) -> Optional[str]:
        claim = self._select_claim(claims)
        if not claim:
            return None
        mainsnak = claim.get("mainsnak", {})
        datavalue = mainsnak.get("datavalue") or {}
        value = datavalue.get("value")
        if not isinstance(value, dict):
            return None
        lat = value.get("latitude")
        lon = value.get("longitude")
        if lat is None or lon is None:
            return None
        try:
            return f"{float(lat):.6f}, {float(lon):.6f}"
        except (TypeError, ValueError):
            return None

    def _extract_gentilicio(self, claims: Optional[list[dict]]) -> Optional[str]:
        if not claims:
            return None
        preferred = self._select_claim(claims)
        candidates = [preferred] if preferred else claims
        texts = []
        for claim in candidates:
            mainsnak = claim.get("mainsnak", {})
            datavalue = mainsnak.get("datavalue") or {}
            value = datavalue.get("value")
            if not isinstance(value, dict):
                continue
            language = value.get("language")
            text = value.get("text")
            if language == "es" and text:
                return text
            if text:
                texts.append(text)
        return texts[0] if texts else None

    def _extract_gdp(self, claims: Optional[list[dict]]) -> Optional[str]:
        value = self._extract_quantity(claims)
        return value
