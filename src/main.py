from __future__ import annotations

import argparse
import logging
import re
import sys
import time
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from uuid import uuid4

import pandas as pd

from .config import settings
from .parse_wikipedia import WikipediaParser
from .wikipedia_api import WikipediaClient
from .wikidata import WikidataClient

REQUIRED_TEXT_FIELDS = [
    "nombre",
    "departamento",
    "coordenadas",
    "alcalde",
    "comunas",
    "poblacion",
    "superficie",
    "altitud",
    "clima",
    "gentilicio",
    "pib",
    "fiestas_mayores",
    "fuente_url",
    "wikidata_id",
]
_NUMERIC_FIELDS = ("poblacion", "superficie", "pib", "altitud")
_NUMERIC_PATTERN = re.compile(r"[-+]?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d+)?")


def _ensure_defaults(row: Dict[str, str | None]) -> None:
    for field in REQUIRED_TEXT_FIELDS:
        row.setdefault(field, "no se encontro")
        if not row[field]:
            row[field] = "no se encontro"


def _parse_numeric(value: str | float | int | None) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    normalized = text.lower()
    if normalized.startswith("no se encontr"):
        return None
    match = _NUMERIC_PATTERN.search(text)
    if not match:
        return None
    number = match.group(0)
    if "," in number and "." in number:
        number = number.replace(".", "").replace(",", ".")
    elif number.count(".") > 1:
        number = number.replace(".", "")
    else:
        number = number.replace(",", ".")
    try:
        return float(number)
    except ValueError:
        return None


def _percent_change(old: Optional[float], new: Optional[float]) -> Optional[float]:
    if old is None or new is None:
        return None
    if old == 0:
        return None
    return abs(new - old) / abs(old)


def _identify_outliers(series: pd.Series) -> List[int]:
    numeric = series.dropna()
    if len(numeric) < 5:
        return []
    q1 = numeric.quantile(0.25)
    q3 = numeric.quantile(0.75)
    iqr = q3 - q1
    if iqr == 0:
        return []
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr
    mask = (series < lower) | (series > upper)
    return series[mask].index.tolist()


def _create_validation_report(df: pd.DataFrame, base_records: List[Dict[str, str]]) -> pd.DataFrame:
    records: List[Dict[str, str]] = []
    seen: set[Tuple[str, str, str]] = set()

    def add_record(ciudad: str, campo: str, valor: str | None, motivo: str, extras: Dict[str, str] | None = None) -> None:
        key = (ciudad, campo, motivo)
        if key in seen:
            return
        payload = {"ciudad": ciudad, "campo": campo, "valor": valor or "", "motivo": motivo}
        if extras:
            payload.update(extras)
        records.append(payload)
        seen.add(key)

    for record in base_records:
        add_record(
            record.get("ciudad", ""),
            record.get("campo", ""),
            record.get("valor"),
            record.get("motivo", "manual"),
            {k: v for k, v in record.items() if k not in {"ciudad", "campo", "valor", "motivo"}},
        )

    for field in _NUMERIC_FIELDS:
        numeric_col = f"{field}_num"
        df[numeric_col] = df[field].apply(_parse_numeric)
        for idx, value in df[numeric_col].items():
            if pd.isna(value):
                add_record(
                    df.loc[idx, "ciudad"],
                    field,
                    df.loc[idx, field],
                    "valor_faltante",
                )
        for idx in _identify_outliers(df[numeric_col]):
            add_record(
                df.loc[idx, "ciudad"],
                field,
                df.loc[idx, field],
                "outlier_iqr",
            )
    return pd.DataFrame(records)


def _write_validation_report(df: pd.DataFrame, path: Path) -> None:
    if df.empty:
        logging.info("Sin hallazgos para reporte de validacion")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(path, index=False)
    logging.info("Reporte de validacion guardado en %s (%s hallazgos)", path, len(df))


def _create_incremental_backup(source: Path) -> Optional[Path]:
    if not source.exists():
        return None
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_name = f"{settings.backup_prefix}_{timestamp}.zip"
    archive_path = settings.backup_dir / archive_name
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, arcname=source.name)
    logging.info("Backup incremental generado en %s", archive_path)
    return archive_path


def _prompt_cities() -> List[str]:
    print("Ingresa las ciudades a investigar. Deja vacio para finalizar.")
    cities: List[str] = []
    while True:
        try:
            value = input("Ciudad: ").strip()
        except EOFError:
            break
        if not value:
            break
        cities.append(value)
    return cities


def _normalize_city_list(cities: Iterable[str]) -> List[str]:
    normalized: List[str] = []
    for value in cities:
        if not value:
            continue
        name = str(value).strip()
        if not name:
            continue
        # Normalizar prefijos comunes (case insensitive)
        prefixes = ["Ciudad de ", "Municipio de ", "Distrito de ", "Villa de "]
        for prefix in prefixes:
            if name.lower().startswith(prefix.lower()):
                name = name[len(prefix):].strip()
                break
        normalized.append(name)
    return normalized


def _load_cities_from_csv(input_csv: Path) -> List[str]:
    try:
        df_in = pd.read_csv(input_csv)
    except Exception as exc:
        logging.error("No se pudo leer el archivo de entrada %s: %s", input_csv, exc)
        raise

    if "ciudad" not in df_in.columns:
        raise ValueError("El archivo de entrada debe contener una columna 'ciudad'.")

    return [str(value).strip() for value in df_in["ciudad"].dropna() if str(value).strip()]


def _resolve_ciudades(
    input_csv: Path | None,
    cities: Optional[Iterable[str]],
    limit: int | None,
) -> List[str]:
    resolved = _normalize_city_list(cities or [])
    if not resolved and input_csv is not None:
        resolved = _load_cities_from_csv(input_csv)
    if limit is not None:
        resolved = resolved[:limit]
    return resolved


def run(
    input_csv: Path | None,
    out_xlsx: Path,
    limit: int | None = None,
    headful: bool = False,
    cities: Optional[Iterable[str]] = None,
) -> None:
    ciudades = _resolve_ciudades(input_csv, cities, limit)
    if not ciudades:
        logging.warning("No se encontraron ciudades para procesar.")
        return

    rows: List[Dict[str, str | None]] = []
    validation_records: List[Dict[str, str]] = []

    parser = WikipediaParser()
    client = WikipediaClient()
    wikidata_client = WikidataClient()
    city_field_keys = list(dict.fromkeys(list(REQUIRED_TEXT_FIELDS) + ["nombre", "fuente_url"]))

    def enrich_with_wikidata(target: Dict[str, str | None], data: Optional[Dict[str, str]]) -> None:
        if not data:
            return
        for key, value in data.items():
            if not value:
                continue
            current = target.get(key)
            if not current or (isinstance(current, str) and current.lower().startswith("no se encontr")):
                target[key] = value

    for idx, ciudad in enumerate(ciudades, start=1):
        logging.info("[%s/%s] Procesando %s", idx, len(ciudades), ciudad)
        row: Dict[str, str | None] = {"ciudad": ciudad, "nombre": ciudad}
        row["id"] = str(uuid4())
        row["resumen"] = "no se encontro"

        metadata = client.get_page_metadata(ciudad)
        if not metadata:
            row["error"] = "sin_wikipedia"
            _ensure_defaults(row)
            rows.append(row)
            continue

        row["fuente_url"] = metadata.url
        row["wikidata_id"] = metadata.wikidata_id or "no se encontro"
        row["wikipedia_rev_id"] = metadata.rev_id
        row["wikipedia_last_modified"] = metadata.last_modified

        html, cache_payload = client.fetch_html(metadata, ciudad)
        cache_payload = cache_payload or {}
        previous_info = dict(cache_payload.get("city_info")) if cache_payload.get("city_info") else None

        wikidata_data: Optional[Dict[str, str]] = cache_payload.get("wikidata")
        if not wikidata_data and metadata.wikidata_id:
            wikidata_data = wikidata_client.get_city_data(metadata.wikidata_id)
            if wikidata_data:
                cache_payload["wikidata"] = wikidata_data

        cached_info = cache_payload.get("city_info")
        parsed_success = False

        logging.info("HTML obtained: %s", bool(html))
        if cached_info and html:
            row.update(cached_info)
            row.setdefault("cache_status", "hit")
        elif not html and cached_info:
            row.update(cached_info)
            row["warning"] = "cache_html_no_disponible"
            row.setdefault("cache_status", "hit")
        elif not html:
            row["error"] = "sin_html"
        else:
            try:
                parsed = parser.parse_city_info(html, metadata.url)
            except Exception as exc:
                logging.exception("Error inesperado parseando Wikipedia para %s", ciudad)
                row["error"] = f"wikipedia_error: {type(exc).__name__}"
            else:
                for field, aliases in parser.SECTION_ALIASES.items():
                    current_value = getattr(parsed, field, "")
                    if isinstance(current_value, str) and current_value.lower().startswith("no se encontr"):
                        section_text = client.get_section_text(
                            ciudad,
                            metadata,
                            aliases,
                            payload=cache_payload,
                        )
                        if section_text:
                            setattr(parsed, field, section_text)

                city_info_dict = asdict(parsed)
                city_info_dict["wikidata_id"] = metadata.wikidata_id or city_info_dict.get("wikidata_id") or "no se encontro"
                for field in _NUMERIC_FIELDS:
                    if city_info_dict.get(field) in {"", None}:
                        city_info_dict[field] = "no se encontro"

                city_info_dict["wikidata_id"] = metadata.wikidata_id or city_info_dict.get("wikidata_id") or "no se encontro"
                for field in _NUMERIC_FIELDS:
                    if city_info_dict.get(field) in {"", None}:
                        city_info_dict[field] = "no se encontro"

                if city_info_dict.get("summary") == "no se encontro":
                    # Intentar Wikipedia extract
                    extract = client.get_extract(metadata.title)
                    if extract:
                        city_info_dict["summary"] = extract[:1100]
                    elif metadata.wikidata_id:
                        # Intentar Wikidata description
                        desc = wikidata_client.get_description(metadata.wikidata_id)
                        if desc:
                            city_info_dict["summary"] = desc[:1100]

                row.update(city_info_dict)
                row["resumen"] = (row.get("summary") or "no se encontro")[:1100]
                row.setdefault("cache_status", "refreshed")
                parsed_success = True

        enrich_with_wikidata(row, wikidata_data)
        if not row.get("nombre"):
            row["nombre"] = ciudad
        if not row.get("wikidata_id"):
            row["wikidata_id"] = metadata.wikidata_id or "no se encontro"

        if parsed_success and previous_info:
            for field in _NUMERIC_FIELDS:
                old_value = _parse_numeric(previous_info.get(field))
                new_value = _parse_numeric(row.get(field))
                change = _percent_change(old_value, new_value)
                if change and change > 0.30:
                    validation_records.append(
                        {
                            "ciudad": ciudad,
                            "campo": field,
                            "valor": row.get(field),
                            "motivo": f"variacion_{change:.2f}",
                            "valor_anterior": previous_info.get(field, "") if previous_info else "",
                        }
                    )

        _ensure_defaults(row)
        rows.append(row)

        snapshot = {key: row.get(key, "no se encontro") for key in city_field_keys}
        cache_payload["city_info"] = snapshot
        cache_payload["metadata"] = metadata.to_dict()
        cache_payload["last_run"] = datetime.now(timezone.utc).isoformat()
        if wikidata_data:
            cache_payload["wikidata"] = wikidata_data
        client.cache.set(
            ciudad,
            cache_payload,
            page_id=getattr(metadata, "page_id", None),
            rev_id=getattr(metadata, "rev_id", None),
            url=metadata.url,
        )

        if settings.between_requests:
            time.sleep(settings.between_requests)

    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    if out_xlsx.exists():
        df_existing = pd.read_excel(out_xlsx)
        existing_dict = {row['ciudad']: row for row in df_existing.to_dict('records')}
        for row in rows:
            existing_dict[row['ciudad']] = row
        combined_rows = list(existing_dict.values())
        output_df = pd.DataFrame(combined_rows)[["id", "ciudad", "resumen", "fuente_url"]]
    else:
        output_df = pd.DataFrame(rows)[["id", "ciudad", "resumen", "fuente_url"]]
    try:
        output_df.to_excel(out_xlsx, index=False)
        logging.info("Archivo generado: %s", out_xlsx)
    except PermissionError:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        new_out_xlsx = out_xlsx.parent / f"{out_xlsx.stem}_{timestamp}{out_xlsx.suffix}"
        output_df.to_excel(new_out_xlsx, index=False)
        logging.warning("Archivo original ocupado, generado: %s", new_out_xlsx)

    validation_df = _create_validation_report(pd.DataFrame(rows), validation_records)
    _write_validation_report(validation_df, settings.validation_report)

    _create_incremental_backup(out_xlsx)


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Robot Wikipedia que extrae datos de ciudades colombianas"
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="CSV con columna 'ciudad'. Si se omite, use --city o --interactive.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=settings.download_path / "ciudades_info.xlsx",
        help="Ruta del Excel de salida.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Procesar solo las primeras N ciudades.")
    parser.add_argument(
        "--headful",
        action="store_true",
        help="Compatibilidad con versiones anteriores. No se utiliza actualmente.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Nivel de logging (DEBUG, INFO, WARNING, ...).",
    )
    parser.add_argument(
        "-c",
        "--city",
        dest="cities",
        action="append",
        help="Ciudad a investigar. Puede repetirse para varias ciudades.",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Solicita ciudades por consola (puede combinarse con --city).",
    )
    return parser.parse_args(argv)


def main(argv: List[str] | None = None) -> None:
    args = parse_args(argv or sys.argv[1:])
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%H:%M:%S",
    )

    city_args = _normalize_city_list(args.cities or [])
    if args.interactive or (not city_args and args.input is None):
        prompted = _prompt_cities()
        city_args.extend(_normalize_city_list(prompted))

    if not city_args and args.input is None:
        logging.warning("No se proporcionaron ciudades ni archivo de entrada. Nada que procesar.")
        return

    run(
        args.input,
        args.out,
        limit=args.limit,
        headful=args.headful,
        cities=city_args,
    )


if __name__ == "__main__":
    main()
