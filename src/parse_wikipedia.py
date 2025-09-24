from bs4 import BeautifulSoup
import re
import requests
import pandas as pd
from typing import Optional, Dict, List
import logging
from dataclasses import dataclass, asdict
import time

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class CityInfo:
    nombre: str
    departamento: str = "no se encontro"
    coordenadas: str = "no se encontro"
    alcalde: str = "no se encontro"
    comunas: str = "no se encontro"
    poblacion: str = "no se encontro"
    superficie: str = "no se encontro"
    altitud: str = "no se encontro"
    clima: str = "no se encontro"
    gentilicio: str = "no se encontro"
    pib: str = "no se encontro"
    fiestas_mayores: str = "no se encontro"
    fuente_url: str = ""
    wikidata_id: Optional[str] = None
    summary: str = "no se encontro"


class WikipediaParser:
    def __init__(self) -> None:
        self._NUMBER_PATTERN = re.compile(r"\d{1,3}(?:[\.,]\d{3})*(?:[\.,]\d+)?")
        self._REF_RE = re.compile(r"\[[^\]]*\]")
        self._PAREN_RE = re.compile(r"\([^)]*\)")
        self._SUPERFICIE_PATTERN = re.compile(
            r"(?P<value>\d{1,3}(?:[\.\,]\d{3})*(?:[\.,]\d+)?)(?:\s*(?:km2|km\^2|kilometros cuadrados|km\u00b2|kil\w+ cuadrados))",
            re.IGNORECASE,
        )
        self._ALTITUDE_PATTERN = re.compile(
            r"(?P<value>\d{1,4}(?:[\.,]\d{3})*(?:[\.,]\d+)?)(?:\s*(?:m\.s\.n\.m|msnm|metros sobre el nivel del mar|m s\.n\.m|metros|m))",
            re.IGNORECASE,
        )

        self.SECTION_ALIASES = {
            "clima": ["Clima", "Climatologia", "Tiempo", "Condiciones climaticas"],
            "comunas": [
                "Organizacion territorial", "Division administrativa", "Comunas", "Barrios",
                "Division politica", "Entidades territoriales"
            ],
            "fiestas_mayores": [
                "Fiestas", "Festividades", "Celebraciones", "Eventos destacados",
                "Eventos culturales", "Fiestas mayores"
            ],
        }

        self.KEYWORDS = {
            "clima": ["clima", "temperatura", "precipit", "meteorolog", "tropical", "humedo", "seco"],
            "comunas": ["comuna", "corregimiento", "barrio", "division", "localidad", "zona"],
            "fiestas_mayores": ["fiesta", "festival", "celebracion", "patrono", "feria"],
        }

        self.INFOBOX_PATTERNS = {
            "departamento": ["Departamento", "Departamento y municipio", "Departamento (*)", "Estado", "Region"],
            "poblacion": ["Poblacion", "Población", "Habitantes", "Poblacion total", "Población total", "Total"],
            "superficie": ["Superficie", "Área", "Area", "Área total", "Area total", "Extension"],
            "altitud": ["Altitud", "Altura", "Elevacion", "Altitud media", "msnm", "m s.n.m."],
            "alcalde": ["Alcalde", "Alcaldesa", "Alcalde municipal", "Intendente"],
            "gentilicio": ["Gentilicio"],
            "pib": ["PIB", "Producto interno bruto", "PIB per capita", "PIB (total)", "PIB municipal"],
            "comunas": ["Comunas", "Subdivisiones", "Division", "Barrios", "Localidades"],
        }

    def _clean_text(self, text: Optional[str]) -> Optional[str]:
        if not text:
            return None
        text = self._REF_RE.sub("", text)
        text = self._PAREN_RE.sub(lambda m: "" if len(m.group()) < 40 else m.group(), text)
        text = re.sub(r"\s+", " ", text).strip()
        return text if text else None

    def _clean_number(self, text: Optional[str]) -> Optional[str]:
        if not text:
            return None
        text = self._clean_text(text)
        if not text:
            return None
        match = self._NUMBER_PATTERN.search(text)
        if not match:
            return None
        value = match.group(0)
        if "," in value and "." in value:
            value = value.replace(".", "").replace(",", ".")
        elif value.count(".") > 1:
            value = value.replace(".", "")
        elif value.count(",") > 1:
            value = value.replace(",", "")
        else:
            value = value.replace(",", ".")
        if value.count(".") == 1:
            integer, fractional = value.split(".", 1)
            if integer.isdigit() and fractional.isdigit() and fractional.endswith("00"):
                value = integer + fractional
        return value or None

    def _lead_paragraphs(self, soup: BeautifulSoup) -> str:
        content = soup.select_one("#mw-content-text")
        if not content:
            return ""
        paragraphs = []
        for p in content.find_all("p"):
            text = p.get_text().strip()
            if text:
                paragraphs.append(text)
            if len(" ".join(paragraphs)) > 1000:
                break
        return " ".join(paragraphs)[:1100]

    def _build_summary(self, soup: BeautifulSoup) -> str:
        lead = self._lead_paragraphs(soup)
        sections = ["Clima", "Economía", "Urbanismo", "Cultura", "Turismo", "Gastronomía"]
        section_texts = []
        for section in sections:
            text = self._extract_section_text(soup, [section])
            if text:
                section_texts.append(text)
        if lead or section_texts:
            summary = lead + " " + " ".join(section_texts)
            return summary.strip()[:1100]
        return "no se encontro"

    def _infobox_cell_text(self, infobox, label_keywords: List[str]) -> Optional[str]:
        if not infobox:
            return None
        for tr in infobox.select("tr"):
            th = tr.find("th")
            if not th:
                continue
            header = th.get_text(" ", strip=True).lower()
            if any(keyword.lower() in header for keyword in label_keywords):
                td = tr.find("td")
                if td:
                    return td.get_text(" ", strip=True)
        return None

    def _extract_section_text(self, soup: BeautifulSoup, titles: List[str], max_chars: int = 1500) -> Optional[str]:
        normalized = [alias.casefold() for alias in titles]
        for header in soup.select("h2, h3, h4"):
            span = header.select_one(".mw-headline")
            if not span:
                continue
            head = span.get_text(" ", strip=True).casefold()
            if head in normalized or any(head.startswith(alias) for alias in normalized):
                chunks: List[str] = []
                for sibling in header.next_siblings:
                    name = getattr(sibling, "name", None)
                    if name in {"h2", "h3", "h4"}:
                        break
                    if name in {"p", "ul", "ol", "div"}:
                        text = sibling.get_text(" ", strip=True)
                        if text:
                            chunks.append(text)
                    if len(" ".join(chunks)) > max_chars:
                        break
                text = self._clean_text(" ".join(chunks))
                if text:
                    return text[:max_chars]
        return None

    def _harvest_by_keywords(self, soup: BeautifulSoup, keywords: List[str], max_chars: int = 1500) -> Optional[str]:
        snippets: List[str] = []
        for element in soup.select("p, ul, ol"):
            text = element.get_text(" ", strip=True)
            lower = text.lower()
            if any(keyword in lower for keyword in keywords):
                cleaned = self._clean_text(text)
                if cleaned and cleaned not in snippets:
                    snippets.append(cleaned)
                if len(" ".join(snippets)) > max_chars:
                    break
        if snippets:
            result = " ".join(snippets)
            return result[:max_chars]
        return None

    def _find_superficie_in_text(self, soup: BeautifulSoup) -> Optional[str]:
        for element in soup.select("p, ul, ol, td"):
            text = element.get_text(" ", strip=True)
            match = self._SUPERFICIE_PATTERN.search(text)
            if match:
                value = match.group("value")
                cleaned = self._clean_number(value)
                if cleaned:
                    return cleaned
        return None

    def _find_altitude_in_text(self, soup: BeautifulSoup) -> Optional[str]:
        infobox = soup.select_one("table.infobox")
        if infobox:
            altitude_text = self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["altitud"])
            if altitude_text:
                match = self._ALTITUDE_PATTERN.search(altitude_text)
                if match:
                    cleaned = self._clean_number(match.group("value"))
                    if cleaned:
                        return cleaned

        for element in soup.select("p, ul, ol, td"):
            text = element.get_text(" ", strip=True)
            match = self._ALTITUDE_PATTERN.search(text)
            if match:
                value = match.group("value")
                cleaned = self._clean_number(value)
                if cleaned:
                    return cleaned
        return None

    def _extract_coordinates(self, soup: BeautifulSoup) -> Optional[str]:
        geo = soup.select_one("span.geo")
        if geo:
            text = self._clean_text(geo.get_text(" ", strip=True))
            if text:
                return text
        lat = soup.select_one("span.latitude")
        lon = soup.select_one("span.longitude")
        if lat and lon:
            lat_text = self._clean_text(lat.get_text(" ", strip=True))
            lon_text = self._clean_text(lon.get_text(" ", strip=True))
            if lat_text and lon_text:
                return f"{lat_text}, {lon_text}"
        return None

    def _find_mayor_info(self, soup: BeautifulSoup) -> Optional[str]:
        infobox = soup.select_one("table.infobox")
        if infobox:
            mayor_text = self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["alcalde"])
            if mayor_text:
                cleaned = self._clean_text(mayor_text)
                if cleaned:
                    return cleaned

        gov_sections = ["Gobierno", "Politica", "Administracion", "Alcaldia", "Autoridades"]
        for section in gov_sections:
            text = self._extract_section_text(soup, [section], max_chars=800)
            if text and ("alcalde" in text.lower() or "alcaldesa" in text.lower()):
                patterns = [
                    r"alcalde[sa]?\s+(?:actual\s+)?(?:es\s+)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)",
                    r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)(?:\s+es\s+)?(?:el\s+)?alcalde[sa]?",
                ]
                for pattern in patterns:
                    match = re.search(pattern, text, re.IGNORECASE)
                    if match:
                        return match.group(1).strip()
        return None

    def parse_city_info(self, html: str, url: str) -> CityInfo:
        soup = BeautifulSoup(html, "lxml")
        info = CityInfo(fuente_url=url, nombre="")

        title = soup.select_one("#firstHeading")
        info.nombre = title.get_text(" ", strip=True) if title else "Desconocido"

        infobox = soup.select_one("table.infobox")
        if infobox:
            info.departamento = self._clean_text(
                self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["departamento"])
            ) or "no se encontro"

            info.poblacion = self._clean_number(
                self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["poblacion"])
            ) or "no se encontro"

            superficie_text = self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["superficie"])
            info.superficie = self._clean_number(superficie_text) or "no se encontro"

            info.gentilicio = self._clean_text(
                self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["gentilicio"])
            ) or "no se encontro"

            info.pib = self._clean_text(
                self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["pib"])
            ) or "no se encontro"

            comunas_text = self._infobox_cell_text(infobox, self.INFOBOX_PATTERNS["comunas"])
            if comunas_text:
                info.comunas = self._clean_text(comunas_text) or "no se encontro"

        if info.superficie == "no se encontro":
            superficie = self._find_superficie_in_text(soup)
            if superficie:
                info.superficie = superficie

        altitude = self._find_altitude_in_text(soup)
        if altitude:
            info.altitud = altitude

        coordinates = self._extract_coordinates(soup)
        if coordinates:
            info.coordenadas = coordinates

        mayor_info = self._find_mayor_info(soup)
        if mayor_info:
            info.alcalde = mayor_info

        if info.comunas == "no se encontro":
            comunas_section = self._extract_section_text(soup, self.SECTION_ALIASES.get("comunas", []))
            if not comunas_section:
                comunas_section = self._harvest_by_keywords(soup, self.KEYWORDS.get("comunas", []), max_chars=600)
            if comunas_section:
                info.comunas = comunas_section

        for field in ("clima", "fiestas_mayores"):
            aliases = self.SECTION_ALIASES.get(field, [])
            text = self._extract_section_text(soup, aliases)
            if not text:
                text = self._harvest_by_keywords(soup, self.KEYWORDS.get(field, []))
            if text:
                setattr(info, field, text)

        info.summary = self._build_summary(soup)

        return info


def parse_city_info(html: str, url: str) -> Dict[str, str]:
    parser = WikipediaParser()
    city_info = parser.parse_city_info(html, url)
    payload = asdict(city_info)
    normalized: Dict[str, str] = {}
    for key, value in payload.items():
        if isinstance(value, str) and value.lower().startswith("no se encontr"):
            normalized[key] = "no se encontro"
        else:
            normalized[key] = value
    return normalized


class WikipediaAPI:
    def __init__(self, user_agent: str = "CityBot/1.0") -> None:
        self.endpoint_template = "https://{lang}.wikipedia.org/w/api.php"
        self.headers = {"User-Agent": user_agent}

    def _request(self, params: dict, lang: str) -> Optional[dict]:
        try:
            resp = requests.get(
                self.endpoint_template.format(lang=lang),
                params=params,
                headers=self.headers,
                timeout=15,
            )
            if not resp.ok:
                logger.debug("Wikipedia API devolvio %s para parametros %s", resp.status_code, params)
                return None
            return resp.json()
        except requests.RequestException as exc:
            logger.warning("Fallo consultando la Wikipedia API: %s", exc)
            return None

    def get_wikipedia_url(self, ciudad: str, lang: str = "es") -> Optional[str]:
        nombre = ciudad.strip()
        if not nombre:
            return None

        base_params = {
            "action": "query",
            "format": "json",
            "prop": "info",
            "inprop": "url",
        }

        search_variants = [
            nombre,
            f"{nombre}, Colombia",
            f"{nombre} (Colombia)",
            f"{nombre} (municipio)",
        ]

        for titulo in search_variants:
            payload = self._request({**base_params, "titles": titulo}, lang)
            full_url = self._extract_fullurl(payload)
            if full_url:
                return full_url

        search_params = {
            "action": "query",
            "format": "json",
            "list": "search",
            "srsearch": f'"{nombre}" Colombia',
            "srlimit": 3,
        }

        payload = self._request(search_params, lang)
        if not payload:
            return None

        search_results = payload.get("query", {}).get("search", [])
        for result in search_results:
            pageid = result.get("pageid")
            if pageid:
                page_payload = self._request({**base_params, "pageids": pageid}, lang)
                full_url = self._extract_fullurl(page_payload)
                if full_url and "colombia" in result.get("title", "").lower():
                    return full_url

        return None

    def _extract_fullurl(self, payload: Optional[dict]) -> Optional[str]:
        if not payload:
            return None
        pages = payload.get("query", {}).get("pages", {})
        for page in pages.values():
            if page.get("missing"):
                continue
            full_url = page.get("fullurl")
            if full_url:
                return full_url
        return None

    def get_page_content(self, url: str) -> Optional[str]:
        try:
            resp = requests.get(url, headers=self.headers, timeout=15)
            if resp.ok:
                return resp.text
        except requests.RequestException as exc:
            logger.warning("Error obteniendo contenido de %s: %s", url, exc)
        return None


class CityDataExtractor:
    def __init__(self) -> None:
        self.wiki_api = WikipediaAPI()
        self.parser = WikipediaParser()

    def extract_city_data(self, ciudades: List[str], delay: float = 1.0) -> List[CityInfo]:
        results = []
        for i, ciudad in enumerate(ciudades):
            logger.info("Procesando %s (%s/%s)", ciudad, i + 1, len(ciudades))
            url = self.wiki_api.get_wikipedia_url(ciudad)
            if not url:
                logger.warning("No se encontro pagina de Wikipedia para %s", ciudad)
                results.append(CityInfo(nombre=ciudad))
                continue

            html_content = self.wiki_api.get_page_content(url)
            if not html_content:
                logger.warning("No se pudo obtener contenido para %s", ciudad)
                results.append(CityInfo(nombre=ciudad, fuente_url=url))
                continue

            try:
                info = self.parser.parse_city_info(html_content, url)
                results.append(info)
            except Exception as exc:
                logger.error("Error procesando %s: %s", ciudad, exc)
                results.append(CityInfo(nombre=ciudad, fuente_url=url))

            if i < len(ciudades) - 1:
                time.sleep(delay)
        return results

    def save_to_excel(self, city_data: List[CityInfo], filename: str = "ciudades_colombia.xlsx") -> pd.DataFrame:
        data: List[Dict[str, str]] = []
        for info in city_data:
            record = {
                "Nombre": info.nombre,
                "Departamento": info.departamento,
                "Coordenadas": info.coordenadas,
                "Alcalde": info.alcalde,
                "Comunas": info.comunas,
                "Poblacion": info.poblacion,
                "Superficie (km2)": info.superficie,
                "Altitud (msnm)": info.altitud,
                "Clima": info.clima,
                "Gentilicio": info.gentilicio,
                "PIB": info.pib,
                "Fiestas mayores": info.fiestas_mayores,
                "Fuente URL": info.fuente_url,
                "Wikidata ID": info.wikidata_id or "no se encontro",
            }
            data.append(record)

        df = pd.DataFrame(data)
        df.to_excel(filename, index=False)
        logger.info("Datos guardados en %s", filename)
        return df


def main() -> None:
    ciudades = [
        "Bogota", "Medellin", "Cali", "Barranquilla", "Cartagena",
        "Cucuta", "Bucaramanga", "Pereira", "Ibague", "Santa Marta",
        "Villavicencio", "Pasto", "Manizales", "Neiva", "Valledupar"
    ]

    extractor = CityDataExtractor()
    city_data = extractor.extract_city_data(ciudades, delay=1.5)
    extractor.save_to_excel(city_data)


if __name__ == "__main__":
    main()
