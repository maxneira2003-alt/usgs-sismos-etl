"""Orquestador de punta a punta para el pipeline ETL de sismos USGS."""

import argparse
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from usgs_etl.config import (
    DATETIME_FORMAT,
    DB_PATH,
    DEFAULT_DAYS,
    DEFAULT_TIMEOUT,
    EXPORTS_DIR,
    PIPELINE_DEFAULT_REGION,
    PROCESSED_DATA_DIR,
    RAW_DATA_DIR,
    REGION_PRESETS,
    REPORTS_DIR,
)
from usgs_etl.extract import (
    ExtractionError,
    parse_datetime_arg,
    resolve_date_range,
    run_extraction,
    to_utc,
)
from usgs_etl.load import (
    connect,
    count_earthquakes,
    export_tables,
    finish_run,
    init_db,
    start_run,
    upsert_earthquakes,
)
from usgs_etl.report import ReportResult, generate_report
from usgs_etl.transform import QualityMetrics, run_transform

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineResult:
    """Resumen completo de una corrida del pipeline ETL."""

    run_id: int
    raw_path: Path
    processed_path: Path
    metrics: QualityMetrics
    loaded_count: int
    total_in_db: int
    exports: dict[str, Path]
    report: ReportResult


def run_pipeline(
    days: int = DEFAULT_DAYS,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    region: str = PIPELINE_DEFAULT_REGION,
    min_magnitude: float | None = None,
    db_path: str | Path = DB_PATH,
    raw_dir: str | Path = RAW_DATA_DIR,
    processed_dir: str | Path = PROCESSED_DATA_DIR,
    exports_dir: str | Path = EXPORTS_DIR,
    reports_dir: str | Path = REPORTS_DIR,
    timeout: float = DEFAULT_TIMEOUT,
    now: datetime | None = None,
) -> PipelineResult:
    """Ejecuta extract -> transform -> load -> report con auditoria en SQLite."""
    now_utc = (to_utc(now) if now is not None else datetime.now(UTC)).replace(
        microsecond=0
    )
    start_utc, end_utc = resolve_date_range(
        start=start_date,
        end=end_date,
        days=days,
        now=now_utc,
    )

    with closing(connect(db_path)) as conn:
        init_db(conn)
        run_id = start_run(
            conn,
            started_at=now_utc,
            region=region,
            start_date=start_utc.strftime(DATETIME_FORMAT),
            end_date=end_utc.strftime(DATETIME_FORMAT),
            min_magnitude=min_magnitude,
        )

        try:
            raw_path = run_extraction(
                start=start_utc,
                end=end_utc,
                min_magnitude=min_magnitude,
                region=region,
                output_dir=raw_dir,
                timeout=timeout,
                now=now_utc,
            )
            transform_result = run_transform(
                raw_path=raw_path,
                processed_dir=processed_dir,
            )
            loaded_count = upsert_earthquakes(
                conn,
                transform_result.dataframe,
                loaded_at=now_utc,
            )
            total_in_db = count_earthquakes(conn)
            exports = export_tables(conn, exports_dir=exports_dir)
            finish_run(
                conn,
                run_id=run_id,
                status="success",
                finished_at=datetime.now(UTC),
                raw_file=raw_path.name,
                raw_count=transform_result.metrics.read_count,
                valid_count=transform_result.metrics.valid_count,
                duplicate_count=transform_result.metrics.duplicate_count,
                discarded_count=transform_result.metrics.discarded_count,
                loaded_count=loaded_count,
            )
        except (ExtractionError, ValueError, OSError, sqlite3.Error) as exc:
            finish_run(
                conn,
                run_id=run_id,
                status="failed",
                finished_at=datetime.now(UTC),
                error_message=str(exc),
            )
            logger.error("Fallo la ejecucion del pipeline (run_id=%d): %s", run_id, exc)
            raise

    report_result = generate_report(db_path=db_path, reports_dir=reports_dir)
    logger.info(
        "Pipeline completado (run_id=%d): validos=%d, cargados=%d, total_bd=%d",
        run_id,
        transform_result.metrics.valid_count,
        loaded_count,
        total_in_db,
    )
    return PipelineResult(
        run_id=run_id,
        raw_path=raw_path,
        processed_path=transform_result.output_path,
        metrics=transform_result.metrics,
        loaded_count=loaded_count,
        total_in_db=total_in_db,
        exports=exports,
        report=report_result,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos del orquestador."""
    parser = argparse.ArgumentParser(
        prog="python -m usgs_etl.pipeline",
        description="Ejecuta el pipeline ETL completo de sismos USGS.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help="Dias hacia atras si no se indica --start-date (por defecto: %(default)s).",
    )
    parser.add_argument(
        "--start-date",
        type=parse_datetime_arg,
        default=None,
        help="Fecha/hora de inicio ISO-8601 (sin zona horaria se asume UTC).",
    )
    parser.add_argument(
        "--end-date",
        type=parse_datetime_arg,
        default=None,
        help="Fecha/hora de fin ISO-8601 (por defecto: hora actual UTC).",
    )
    parser.add_argument(
        "--region",
        choices=list(REGION_PRESETS),
        default=PIPELINE_DEFAULT_REGION,
        help="Preajuste geografico (por defecto: %(default)s).",
    )
    parser.add_argument(
        "--min-mag",
        type=float,
        default=None,
        help="Magnitud minima opcional entre -1.0 y 10.0.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DB_PATH,
        help="Ruta a la base SQLite (por defecto: data/usgs_sismos.db).",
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
    """Punto de entrada CLI para ejecutar el pipeline completo."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        result = run_pipeline(
            days=args.days,
            start_date=args.start_date,
            end_date=args.end_date,
            region=args.region,
            min_magnitude=args.min_mag,
            db_path=args.db_path,
            timeout=args.timeout,
        )
    except (ExtractionError, ValueError, OSError, sqlite3.Error) as exc:
        logger.error("Error en el pipeline: %s", exc)
        return 1

    print(
        f"Run ID: {result.run_id} | Leidos: {result.metrics.read_count} | "
        f"Validos: {result.metrics.valid_count} | "
        f"Duplicados: {result.metrics.duplicate_count} | "
        f"Descartados: {result.metrics.discarded_count} | "
        f"Cargados: {result.loaded_count} | Total en BD: {result.total_in_db}"
    )
    for key, path in result.exports.items():
        print(f"Export {key}: {path}")
    print(f"Reporte MD: {result.report.markdown_path}")
    print(f"Reporte HTML: {result.report.html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
