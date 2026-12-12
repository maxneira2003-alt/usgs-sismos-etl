"""Capa de transformacion, validacion y deduplicacion de eventos GeoJSON."""

import argparse
import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from usgs_etl.config import (
    CHILE_TZ,
    DATETIME_FORMAT,
    DEPTH_CATEGORIES,
    EVENT_COLUMNS,
    MAG_CATEGORIES,
    MISSING_CATEGORY,
    PROCESSED_DATA_DIR,
    RAW_DATA_DIR,
)
from usgs_etl.extract import ExtractionError, validate_geojson

logger = logging.getLogger(__name__)

_RAW_COLUMNS = [
    "event_id",
    "time",
    "updated",
    "mag",
    "magType",
    "place",
    "status",
    "tsunami",
    "sig",
    "url",
    "longitude",
    "latitude",
    "depth_km",
]


@dataclass(frozen=True)
class QualityMetrics:
    """Metricas de calidad obtenidas al transformar un lote crudo."""

    read_count: int
    valid_count: int
    duplicate_count: int
    discarded_count: int


@dataclass(frozen=True)
class TransformResult:
    """Resultado completo de la capa de transformacion."""

    dataframe: pd.DataFrame
    metrics: QualityMetrics
    source_path: Path
    output_path: Path


def _categorize_value(value: object, rules: list[tuple[float, str]]) -> str:
    """Clasifica un valor numerico segun una lista ordenada de umbrales."""
    if value is None or isinstance(value, bool) or pd.isna(value):
        return MISSING_CATEGORY
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return MISSING_CATEGORY
    if not math.isfinite(numeric):
        return MISSING_CATEGORY
    for threshold, label in rules:
        if numeric >= threshold:
            return label
    return MISSING_CATEGORY


def categorize_magnitude(value: object) -> str:
    """Asigna categoria sismica segun magnitud."""
    return _categorize_value(value, MAG_CATEGORIES)


def categorize_depth(value: object) -> str:
    """Asigna categoria segun profundidad focal en kilometros."""
    return _categorize_value(value, DEPTH_CATEGORIES)


def find_latest_raw_file(raw_dir: str | Path = RAW_DATA_DIR) -> Path:
    """Retorna el archivo GeoJSON/JSON mas reciente en la carpeta de crudos."""
    target_dir = Path(raw_dir)
    if not target_dir.is_dir():
        raise FileNotFoundError(
            f"La carpeta de archivos crudos no existe: {target_dir}"
        )

    candidates = [
        path
        for pattern in ("*.geojson", "*.json")
        for path in target_dir.glob(pattern)
        if path.is_file()
    ]
    if not candidates:
        raise FileNotFoundError(
            f"No se encontraron archivos GeoJSON/JSON en {target_dir}"
        )

    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_raw_geojson(path: str | Path) -> dict[str, Any]:
    """Carga y valida la estructura basica de un archivo GeoJSON crudo."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"No se encontro el archivo crudo: {file_path}")

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(
            f"El archivo crudo no contiene JSON valido: {file_path}"
        ) from exc

    return validate_geojson(payload)


def _extract_feature_row(feature: object) -> dict[str, Any]:
    """Extrae campos planos desde un objeto Feature de GeoJSON."""
    if not isinstance(feature, dict):
        return {col: None for col in _RAW_COLUMNS}

    props = feature.get("properties")
    if not isinstance(props, dict):
        props = {}

    geometry = feature.get("geometry")
    coords: list[Any] | tuple[Any, ...] = []
    if isinstance(geometry, dict):
        raw_coords = geometry.get("coordinates")
        if isinstance(raw_coords, (list, tuple)):
            coords = raw_coords

    return {
        "event_id": feature.get("id"),
        "time": props.get("time"),
        "updated": props.get("updated"),
        "mag": props.get("mag"),
        "magType": props.get("magType"),
        "place": props.get("place"),
        "status": props.get("status"),
        "tsunami": props.get("tsunami"),
        "sig": props.get("sig"),
        "url": props.get("url"),
        "longitude": coords[0] if len(coords) > 0 else None,
        "latitude": coords[1] if len(coords) > 1 else None,
        "depth_km": coords[2] if len(coords) > 2 else None,
    }


def flatten_features(features: list[Any]) -> pd.DataFrame:
    """Aplana la lista de features GeoJSON en un DataFrame crudo."""
    if not features:
        return pd.DataFrame(columns=_RAW_COLUMNS)
    rows = [_extract_feature_row(feature) for feature in features]
    return pd.DataFrame(rows, columns=_RAW_COLUMNS)


def _clean_optional_text(series: pd.Series) -> pd.Series:
    """Normaliza valores faltantes de columnas de texto a None."""
    return series.map(
        lambda val: (
            str(val).strip()
            if val is not None and not pd.isna(val) and str(val).strip()
            else None
        )
    )


def clean_events(raw_df: pd.DataFrame) -> tuple[pd.DataFrame, QualityMetrics]:
    """Limpia, valida, categoriza y deduplica eventos sismicos."""
    read_count = len(raw_df)
    if read_count == 0:
        empty_df = pd.DataFrame(columns=EVENT_COLUMNS)
        return empty_df, QualityMetrics(
            read_count=0,
            valid_count=0,
            duplicate_count=0,
            discarded_count=0,
        )

    df = raw_df.copy()
    event_ids = _clean_optional_text(df["event_id"])
    time_dt = pd.to_datetime(
        pd.to_numeric(df["time"], errors="coerce"), unit="ms", utc=True
    )
    updated_dt = pd.to_datetime(
        pd.to_numeric(df["updated"], errors="coerce"),
        unit="ms",
        utc=True,
    )
    magnitude = pd.to_numeric(df["mag"], errors="coerce").astype("float64")
    longitude = pd.to_numeric(df["longitude"], errors="coerce").astype("float64")
    latitude = pd.to_numeric(df["latitude"], errors="coerce").astype("float64")
    depth_km = pd.to_numeric(df["depth_km"], errors="coerce").astype("float64")
    tsunami = pd.to_numeric(df["tsunami"], errors="coerce").astype("Int64")
    sig = pd.to_numeric(df["sig"], errors="coerce").astype("Int64")

    valid_mask = (
        event_ids.notna()
        & time_dt.notna()
        & latitude.notna()
        & longitude.notna()
        & latitude.between(-90.0, 90.0)
        & longitude.between(-180.0, 180.0)
    )
    discarded_count = int((~valid_mask).sum())
    if discarded_count > 0:
        logger.warning(
            "Se descartaron %d eventos por campos obligatorios o coordenadas invalidas.",
            discarded_count,
        )

    if int(valid_mask.sum()) == 0:
        empty_df = pd.DataFrame(columns=EVENT_COLUMNS)
        return empty_df, QualityMetrics(
            read_count=read_count,
            valid_count=0,
            duplicate_count=0,
            discarded_count=discarded_count,
        )

    cleaned = pd.DataFrame(
        {
            "event_id": event_ids.loc[valid_mask],
            "_time_dt": time_dt.loc[valid_mask],
            "_updated_dt": updated_dt.loc[valid_mask],
            "magnitude": magnitude.loc[valid_mask],
            "mag_type": _clean_optional_text(df.loc[valid_mask, "magType"]),
            "place": _clean_optional_text(df.loc[valid_mask, "place"]),
            "status": _clean_optional_text(df.loc[valid_mask, "status"]),
            "tsunami": tsunami.loc[valid_mask],
            "sig": sig.loc[valid_mask],
            "url": _clean_optional_text(df.loc[valid_mask, "url"]),
            "longitude": longitude.loc[valid_mask],
            "latitude": latitude.loc[valid_mask],
            "depth_km": depth_km.loc[valid_mask],
        }
    )

    before_dedupe = len(cleaned)
    cleaned = cleaned.sort_values(
        "_updated_dt",
        na_position="first",
        kind="mergesort",
    ).drop_duplicates(subset=["event_id"], keep="last")
    duplicate_count = before_dedupe - len(cleaned)

    cleaned["time_utc"] = cleaned["_time_dt"].dt.strftime(DATETIME_FORMAT)
    cleaned["time_chile"] = (
        cleaned["_time_dt"].dt.tz_convert(CHILE_TZ).dt.strftime(DATETIME_FORMAT)
    )
    cleaned["updated_utc"] = cleaned["_updated_dt"].map(
        lambda ts: ts.strftime(DATETIME_FORMAT) if pd.notna(ts) else None
    )
    cleaned["mag_category"] = cleaned["magnitude"].map(categorize_magnitude)
    cleaned["depth_category"] = cleaned["depth_km"].map(categorize_depth)

    result = (
        cleaned[EVENT_COLUMNS]
        .sort_values("time_utc", ascending=False, kind="mergesort")
        .reset_index(drop=True)
    )
    metrics = QualityMetrics(
        read_count=read_count,
        valid_count=len(result),
        duplicate_count=duplicate_count,
        discarded_count=discarded_count,
    )
    return result, metrics


def save_processed_csv(
    df: pd.DataFrame,
    processed_dir: str | Path,
    source_path: str | Path,
) -> Path:
    """Guarda el DataFrame limpio en CSV dentro de la carpeta procesada."""
    target_dir = Path(processed_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{Path(source_path).stem}_limpio.csv"
    df.to_csv(output_path, index=False, encoding="utf-8")
    return output_path


def run_transform(
    raw_path: str | Path | None = None,
    raw_dir: str | Path = RAW_DATA_DIR,
    processed_dir: str | Path = PROCESSED_DATA_DIR,
) -> TransformResult:
    """Ejecuta la transformacion completa de un archivo GeoJSON crudo."""
    source = Path(raw_path) if raw_path is not None else find_latest_raw_file(raw_dir)
    payload = load_raw_geojson(source)
    raw_df = flatten_features(payload["features"])
    clean_df, metrics = clean_events(raw_df)
    output_path = save_processed_csv(
        clean_df,
        processed_dir=processed_dir,
        source_path=source,
    )

    logger.info(
        "Transformacion completada (%s): leidos=%d, validos=%d, duplicados=%d, "
        "descartados=%d -> %s",
        source.name,
        metrics.read_count,
        metrics.valid_count,
        metrics.duplicate_count,
        metrics.discarded_count,
        output_path,
    )
    return TransformResult(
        dataframe=clean_df,
        metrics=metrics,
        source_path=source,
        output_path=output_path,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para la transformacion."""
    parser = argparse.ArgumentParser(
        prog="python -m usgs_etl.transform",
        description="Transforma y valida un GeoJSON crudo de USGS a CSV limpio.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Ruta a un GeoJSON crudo (por defecto: el mas reciente en data/raw).",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=RAW_DATA_DIR,
        help="Carpeta donde buscar archivos crudos (por defecto: data/raw).",
    )
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=PROCESSED_DATA_DIR,
        help="Carpeta destino para el CSV limpio (por defecto: data/processed).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Activa logs detallados (nivel DEBUG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI para la transformacion."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        result = run_transform(
            raw_path=args.input,
            raw_dir=args.raw_dir,
            processed_dir=args.processed_dir,
        )
    except (FileNotFoundError, ValueError, ExtractionError) as exc:
        logger.error("Error en la transformacion: %s", exc)
        return 1

    print(
        f"Leidos: {result.metrics.read_count} | Validos: {result.metrics.valid_count} | "
        f"Duplicados: {result.metrics.duplicate_count} | "
        f"Descartados: {result.metrics.discarded_count}"
    )
    print(result.output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
