"""Capa de extraccion de eventos sismicos desde la API GeoJSON de USGS."""

import argparse
import json
import logging
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from usgs_etl.config import (
    DEFAULT_DAYS,
    DEFAULT_REGION,
    DEFAULT_TIMEOUT,
    RAW_DATA_DIR,
    REGION_PRESETS,
    USGS_API_URL,
)

logger = logging.getLogger(__name__)

_ISO_API_FORMAT = "%Y-%m-%dT%H:%M:%S"
_FILENAME_TS_FORMAT = "%Y%m%dT%H%M%SZ"


class ExtractionError(Exception):
    """Error base para fallos durante la extraccion desde USGS."""


class ApiRequestError(ExtractionError):
    """Error de red, timeout o codigo HTTP inesperado al consultar USGS."""


class InvalidGeoJSONError(ExtractionError):
    """Error por respuesta no JSON o estructura GeoJSON incompleta."""


def to_utc(value: datetime) -> datetime:
    """Convierte un datetime a UTC; si es naive, se asume en UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def resolve_date_range(
    start: datetime | None = None,
    end: datetime | None = None,
    days: int = DEFAULT_DAYS,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Resuelve y valida el rango [start, end) en UTC sin microsegundos."""
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise ValueError("El parametro 'days' debe ser un entero positivo.")

    reference_now = to_utc(now) if now is not None else datetime.now(UTC)
    end_utc = (to_utc(end) if end is not None else reference_now).replace(microsecond=0)
    start_utc = (
        to_utc(start) if start is not None else end_utc - timedelta(days=days)
    ).replace(microsecond=0)

    if start_utc >= end_utc:
        raise ValueError(
            "La fecha de inicio debe ser anterior a la fecha de fin en UTC."
        )

    return start_utc, end_utc


def build_query_params(
    start: datetime,
    end: datetime,
    min_magnitude: float | None = None,
    region: str = DEFAULT_REGION,
) -> dict[str, str | float]:
    """Construye y valida los parametros de consulta para la API de USGS."""
    start_utc = to_utc(start).replace(microsecond=0)
    end_utc = to_utc(end).replace(microsecond=0)
    if start_utc >= end_utc:
        raise ValueError(
            "La fecha de inicio debe ser anterior a la fecha de fin en UTC."
        )

    if region not in REGION_PRESETS:
        valid_regions = ", ".join(REGION_PRESETS)
        raise ValueError(
            f"Region desconocida: {region!r}. Regiones validas: {valid_regions}."
        )

    if min_magnitude is not None and (
        isinstance(min_magnitude, bool)
        or not math.isfinite(min_magnitude)
        or not (-1.0 <= float(min_magnitude) <= 10.0)
    ):
        raise ValueError(
            "La magnitud minima debe ser un numero finito entre -1.0 y 10.0."
        )

    params: dict[str, str | float] = {
        "format": "geojson",
        "starttime": start_utc.strftime(_ISO_API_FORMAT),
        "endtime": end_utc.strftime(_ISO_API_FORMAT),
        "orderby": "time",
    }

    if min_magnitude is not None:
        params["minmagnitude"] = float(min_magnitude)

    bbox = REGION_PRESETS[region]
    if bbox is not None:
        params["minlatitude"] = bbox.min_latitude
        params["maxlatitude"] = bbox.max_latitude
        params["minlongitude"] = bbox.min_longitude
        params["maxlongitude"] = bbox.max_longitude

    return params


def validate_geojson(data: object) -> dict[str, Any]:
    """Valida que la respuesta tenga estructura basica de FeatureCollection."""
    if not isinstance(data, dict):
        raise InvalidGeoJSONError(
            "Estructura GeoJSON invalida: la respuesta debe ser un objeto JSON."
        )

    if data.get("type") != "FeatureCollection":
        raise InvalidGeoJSONError(
            "Estructura GeoJSON invalida: se esperaba type='FeatureCollection', "
            f"se obtuvo {data.get('type')!r}."
        )

    if not isinstance(data.get("features"), list):
        raise InvalidGeoJSONError(
            "Estructura GeoJSON invalida: el campo 'features' debe ser una lista."
        )

    return data


def fetch_geojson(
    params: dict[str, str | float],
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Consulta la API de USGS y retorna el GeoJSON validado."""
    logger.info("Consultando API de USGS (%s) con params=%s", USGS_API_URL, params)
    try:
        response = requests.get(USGS_API_URL, params=params, timeout=timeout)
    except requests.Timeout as exc:
        raise ApiRequestError(
            f"Timeout al consultar la API de USGS tras {timeout}s."
        ) from exc
    except requests.RequestException as exc:
        raise ApiRequestError(
            f"Error de red al consultar la API de USGS: {exc}"
        ) from exc

    if response.status_code != 200:
        snippet = (response.text or "")[:200].strip()
        raise ApiRequestError(
            f"La API de USGS devolvio codigo HTTP {response.status_code}: {snippet}"
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidGeoJSONError(
            "La respuesta de la API de USGS no es un JSON valido."
        ) from exc

    validated = validate_geojson(payload)
    logger.debug(
        "GeoJSON recibido correctamente con %d eventos.",
        len(validated["features"]),
    )
    return validated


def build_raw_filename(
    start: datetime,
    end: datetime,
    extracted_at: datetime,
    region: str,
) -> str:
    """Construye un nombre trazable para el archivo crudo en UTC."""
    start_str = to_utc(start).strftime(_FILENAME_TS_FORMAT)
    end_str = to_utc(end).strftime(_FILENAME_TS_FORMAT)
    ext_str = to_utc(extracted_at).strftime(_FILENAME_TS_FORMAT)
    return f"usgs_{region}_{start_str}_{end_str}_ext{ext_str}.geojson"


def save_raw_geojson(
    data: dict[str, Any],
    output_dir: str | Path,
    filename: str,
) -> Path:
    """Guarda el GeoJSON crudo en disco asegurando la creacion de la carpeta."""
    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / filename
    output_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return output_path


def run_extraction(
    start: datetime | None = None,
    end: datetime | None = None,
    days: int = DEFAULT_DAYS,
    min_magnitude: float | None = None,
    region: str = DEFAULT_REGION,
    output_dir: str | Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    now: datetime | None = None,
) -> Path:
    """Ejecuta el flujo completo de extraccion y retorna la ruta del archivo."""
    if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("El parametro 'timeout' debe ser un numero positivo.")

    extracted_at = (to_utc(now) if now is not None else datetime.now(UTC)).replace(
        microsecond=0
    )
    start_utc, end_utc = resolve_date_range(
        start=start,
        end=end,
        days=days,
        now=extracted_at,
    )
    params = build_query_params(
        start=start_utc,
        end=end_utc,
        min_magnitude=min_magnitude,
        region=region,
    )

    data = fetch_geojson(params=params, timeout=timeout)
    filename = build_raw_filename(
        start=start_utc,
        end=end_utc,
        extracted_at=extracted_at,
        region=region,
    )
    destination = Path(output_dir) if output_dir is not None else RAW_DATA_DIR
    saved_path = save_raw_geojson(data=data, output_dir=destination, filename=filename)

    logger.info(
        "Extraccion completada: %d eventos guardados en %s",
        len(data["features"]),
        saved_path,
    )
    return saved_path


def parse_datetime_arg(value: str) -> datetime:
    """Parsea una fecha/hora ISO-8601 de CLI y la normaliza a UTC."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Formato de fecha invalido: {value!r}. "
            "Usa formato ISO-8601 (ej. 2026-12-01 o 2026-12-01T12:00:00Z)."
        ) from exc
    return to_utc(parsed)


def build_arg_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para la extraccion."""
    parser = argparse.ArgumentParser(
        prog="python -m usgs_etl.extract",
        description=(
            "Extrae eventos sismicos GeoJSON desde USGS y los guarda en data/raw/. "
            "Las fechas sin zona horaria se interpretan en UTC."
        ),
    )
    parser.add_argument(
        "--start",
        type=parse_datetime_arg,
        default=None,
        help="Fecha/hora de inicio en ISO-8601 (sin zona horaria se asume UTC).",
    )
    parser.add_argument(
        "--end",
        type=parse_datetime_arg,
        default=None,
        help="Fecha/hora de fin en ISO-8601 (por defecto: hora actual en UTC).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help="Dias hacia atras si no se indica --start (por defecto: %(default)s).",
    )
    parser.add_argument(
        "--min-magnitude",
        type=float,
        default=None,
        help="Magnitud minima opcional entre -1.0 y 10.0.",
    )
    parser.add_argument(
        "--region",
        choices=list(REGION_PRESETS),
        default=DEFAULT_REGION,
        help="Preajuste geografico de consulta (por defecto: %(default)s).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Carpeta destino para el GeoJSON crudo (por defecto: data/raw).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Timeout HTTP en segundos (por defecto: %(default)s).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Activa logs detallados (nivel DEBUG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI para ejecutar la extraccion."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        saved_path = run_extraction(
            start=args.start,
            end=args.end,
            days=args.days,
            min_magnitude=args.min_magnitude,
            region=args.region,
            output_dir=args.output_dir,
            timeout=args.timeout,
        )
    except (ExtractionError, ValueError) as exc:
        logger.error("Error en la extraccion: %s", exc)
        return 1

    print(saved_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
