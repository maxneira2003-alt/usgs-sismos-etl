"""Capa de carga incremental en SQLite y exportacion analitica para Power BI."""

import argparse
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from usgs_etl.config import (
    DATETIME_FORMAT,
    DB_PATH,
    EVENT_COLUMNS,
    EXPORTS_DIR,
    MAG_CATEGORY_ORDER,
    PROCESSED_DATA_DIR,
)
from usgs_etl.extract import to_utc

logger = logging.getLogger(__name__)

_DB_COLUMNS = [*EVENT_COLUMNS, "loaded_at_utc"]
_NON_PK_COLUMNS = [col for col in _DB_COLUMNS if col != "event_id"]


@dataclass(frozen=True)
class LoadResult:
    """Resultado de la carga a SQLite y exportacion de tablas."""

    loaded_count: int
    total_in_db: int
    exports: dict[str, Path]
    run_id: int


def connect(db_path: str | Path = DB_PATH) -> sqlite3.Connection:
    """Abre una conexion SQLite creando la carpeta contenedora si hace falta."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _build_category_order_case() -> str:
    """Genera la expresion SQL CASE segun MAG_CATEGORY_ORDER."""
    clauses = [
        f"WHEN '{category}' THEN {index}"
        for index, category in enumerate(MAG_CATEGORY_ORDER, start=1)
    ]
    return (
        f"CASE mag_category {' '.join(clauses)} ELSE {len(MAG_CATEGORY_ORDER) + 1} END"
    )


def init_db(conn: sqlite3.Connection) -> None:
    """Crea tablas, indices y vistas analiticas en la base SQLite."""
    category_order_case = _build_category_order_case()
    schema_sql = f"""
    CREATE TABLE IF NOT EXISTS earthquakes (
        event_id TEXT PRIMARY KEY,
        time_utc TEXT NOT NULL,
        time_chile TEXT,
        updated_utc TEXT,
        magnitude REAL,
        mag_type TEXT,
        place TEXT,
        status TEXT,
        tsunami INTEGER,
        sig INTEGER,
        url TEXT,
        longitude REAL NOT NULL,
        latitude REAL NOT NULL,
        depth_km REAL,
        mag_category TEXT,
        depth_category TEXT,
        loaded_at_utc TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_earthquakes_time_utc
        ON earthquakes(time_utc);
    CREATE INDEX IF NOT EXISTS idx_earthquakes_magnitude
        ON earthquakes(magnitude);
    CREATE INDEX IF NOT EXISTS idx_earthquakes_mag_category
        ON earthquakes(mag_category);

    CREATE TABLE IF NOT EXISTS pipeline_runs (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at_utc TEXT NOT NULL,
        finished_at_utc TEXT,
        region TEXT,
        start_date TEXT,
        end_date TEXT,
        min_magnitude REAL,
        raw_file TEXT,
        raw_count INTEGER,
        valid_count INTEGER,
        duplicate_count INTEGER,
        discarded_count INTEGER,
        loaded_count INTEGER,
        status TEXT NOT NULL,
        error_message TEXT
    );

    DROP VIEW IF EXISTS vw_daily_summary;
    CREATE VIEW vw_daily_summary AS
    SELECT
        date(time_chile) AS event_date_chile,
        COUNT(*) AS event_count,
        ROUND(AVG(magnitude), 2) AS avg_magnitude,
        MAX(magnitude) AS max_magnitude,
        ROUND(AVG(depth_km), 2) AS avg_depth_km
    FROM earthquakes
    WHERE time_chile IS NOT NULL
    GROUP BY date(time_chile)
    ORDER BY event_date_chile ASC;

    DROP VIEW IF EXISTS vw_mag_category_summary;
    CREATE VIEW vw_mag_category_summary AS
    SELECT
        mag_category,
        COUNT(*) AS event_count,
        ROUND(AVG(magnitude), 2) AS avg_magnitude,
        ROUND(
            100.0 * COUNT(*) / NULLIF((SELECT COUNT(*) FROM earthquakes), 0),
            2
        ) AS pct_events
    FROM earthquakes
    GROUP BY mag_category
    ORDER BY {category_order_case};

    DROP VIEW IF EXISTS vw_top_events;
    CREATE VIEW vw_top_events AS
    SELECT
        event_id,
        time_utc,
        time_chile,
        magnitude,
        mag_type,
        place,
        depth_km,
        sig,
        tsunami,
        url
    FROM earthquakes
    WHERE magnitude IS NOT NULL
    ORDER BY magnitude DESC, sig DESC, time_utc DESC;
    """
    conn.executescript(schema_sql)
    conn.commit()


def _to_sql_value(value: Any) -> Any:
    """Convierte escalares de pandas/numpy a tipos nativos compatibles con SQLite."""
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def upsert_earthquakes(
    conn: sqlite3.Connection,
    df: pd.DataFrame,
    loaded_at: datetime | None = None,
) -> int:
    """Inserta o actualiza eventos en earthquakes sin generar duplicados."""
    if df.empty:
        return 0

    missing_cols = [col for col in EVENT_COLUMNS if col not in df.columns]
    if missing_cols:
        raise ValueError(
            f"Faltan columnas requeridas para cargar en SQLite: {missing_cols}"
        )

    loaded_dt = to_utc(loaded_at) if loaded_at is not None else datetime.now(UTC)
    loaded_at_str = loaded_dt.strftime(DATETIME_FORMAT)

    columns_sql = ", ".join(_DB_COLUMNS)
    placeholders = ", ".join("?" for _ in _DB_COLUMNS)
    update_assignments = ", ".join(f"{col} = excluded.{col}" for col in _NON_PK_COLUMNS)

    sql = f"""
    INSERT INTO earthquakes ({columns_sql})
    VALUES ({placeholders})
    ON CONFLICT(event_id) DO UPDATE SET
        {update_assignments}
    WHERE excluded.updated_utc IS NOT NULL
      AND (
          earthquakes.updated_utc IS NULL
          OR excluded.updated_utc > earthquakes.updated_utc
      );
    """

    ordered_df = df[EVENT_COLUMNS]
    rows = [
        (*(_to_sql_value(val) for val in row), loaded_at_str)
        for row in ordered_df.itertuples(index=False, name=None)
    ]

    conn.executemany(sql, rows)
    conn.commit()
    return len(rows)


def count_earthquakes(conn: sqlite3.Connection) -> int:
    """Retorna la cantidad total de sismos almacenados en SQLite."""
    row = conn.execute("SELECT COUNT(*) FROM earthquakes").fetchone()
    return int(row[0]) if row is not None else 0


def start_run(
    conn: sqlite3.Connection,
    started_at: datetime,
    region: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    min_magnitude: float | None = None,
) -> int:
    """Registra el inicio de una corrida del pipeline en pipeline_runs."""
    started_str = to_utc(started_at).strftime(DATETIME_FORMAT)
    cursor = conn.execute(
        """
        INSERT INTO pipeline_runs (
            started_at_utc,
            region,
            start_date,
            end_date,
            min_magnitude,
            status
        )
        VALUES (?, ?, ?, ?, ?, 'running')
        """,
        (started_str, region, start_date, end_date, min_magnitude),
    )
    conn.commit()
    if cursor.lastrowid is None:
        raise RuntimeError("No se pudo obtener el run_id insertado en pipeline_runs.")
    return int(cursor.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    finished_at: datetime | None = None,
    raw_file: str | None = None,
    raw_count: int | None = None,
    valid_count: int | None = None,
    duplicate_count: int | None = None,
    discarded_count: int | None = None,
    loaded_count: int | None = None,
    error_message: str | None = None,
) -> None:
    """Actualiza el cierre y metricas de una corrida en pipeline_runs."""
    finished_dt = to_utc(finished_at) if finished_at is not None else datetime.now(UTC)
    finished_str = finished_dt.strftime(DATETIME_FORMAT)
    conn.execute(
        """
        UPDATE pipeline_runs
        SET finished_at_utc = ?,
            raw_file = ?,
            raw_count = ?,
            valid_count = ?,
            duplicate_count = ?,
            discarded_count = ?,
            loaded_count = ?,
            status = ?,
            error_message = ?
        WHERE run_id = ?
        """,
        (
            finished_str,
            raw_file,
            raw_count,
            valid_count,
            duplicate_count,
            discarded_count,
            loaded_count,
            status,
            error_message,
            run_id,
        ),
    )
    conn.commit()


def export_tables(
    conn: sqlite3.Connection,
    exports_dir: str | Path = EXPORTS_DIR,
) -> dict[str, Path]:
    """Exporta las tablas y vistas analiticas a CSV con BOM UTF-8 para Power BI."""
    target_dir = Path(exports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    queries = {
        "earthquakes_clean": "SELECT * FROM earthquakes ORDER BY time_utc DESC",
        "daily_summary": "SELECT * FROM vw_daily_summary",
        "mag_category_summary": "SELECT * FROM vw_mag_category_summary",
    }

    outputs: dict[str, Path] = {}
    for name, query in queries.items():
        df = pd.read_sql_query(query, conn)
        out_path = target_dir / f"{name}.csv"
        df.to_csv(out_path, index=False, encoding="utf-8-sig")
        outputs[name] = out_path

    return outputs


def find_latest_processed_csv(processed_dir: str | Path = PROCESSED_DATA_DIR) -> Path:
    """Retorna el CSV limpio mas reciente en data/processed/."""
    target_dir = Path(processed_dir)
    if not target_dir.is_dir():
        raise FileNotFoundError(
            f"La carpeta de archivos procesados no existe: {target_dir}"
        )

    candidates = [path for path in target_dir.glob("*_limpio.csv") if path.is_file()]
    if not candidates:
        candidates = [path for path in target_dir.glob("*.csv") if path.is_file()]
    if not candidates:
        raise FileNotFoundError(f"No se encontraron archivos CSV en {target_dir}")

    return max(candidates, key=lambda path: path.stat().st_mtime)


def read_processed_csv(path: str | Path) -> pd.DataFrame:
    """Lee un CSV limpio preservando tipos de event_id, tsunami y sig."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"No se encontro el CSV procesado: {file_path}")

    df = pd.read_csv(file_path, dtype={"event_id": str}, encoding="utf-8")
    for int_col in ("tsunami", "sig"):
        if int_col in df.columns:
            df[int_col] = pd.to_numeric(df[int_col], errors="coerce").astype("Int64")
    return df


def run_load(
    processed_csv: str | Path | None = None,
    processed_dir: str | Path = PROCESSED_DATA_DIR,
    db_path: str | Path = DB_PATH,
    exports_dir: str | Path = EXPORTS_DIR,
) -> LoadResult:
    """Carga un CSV procesado en SQLite y genera los CSV de exportacion."""
    csv_path = (
        Path(processed_csv)
        if processed_csv is not None
        else find_latest_processed_csv(processed_dir)
    )
    df = read_processed_csv(csv_path)
    now_utc = datetime.now(UTC)

    with closing(connect(db_path)) as conn:
        init_db(conn)
        run_id = start_run(conn, started_at=now_utc)
        try:
            loaded_count = upsert_earthquakes(conn, df, loaded_at=now_utc)
            total_in_db = count_earthquakes(conn)
            exports = export_tables(conn, exports_dir=exports_dir)
            finish_run(
                conn,
                run_id=run_id,
                status="success",
                finished_at=datetime.now(UTC),
                valid_count=len(df),
                loaded_count=loaded_count,
            )
        except Exception as exc:
            finish_run(
                conn,
                run_id=run_id,
                status="failed",
                finished_at=datetime.now(UTC),
                error_message=str(exc),
            )
            raise

    logger.info(
        "Carga completada (run_id=%d): procesados=%d, total_en_bd=%d",
        run_id,
        loaded_count,
        total_in_db,
    )
    return LoadResult(
        loaded_count=loaded_count,
        total_in_db=total_in_db,
        exports=exports,
        run_id=run_id,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para la capa de carga."""
    parser = argparse.ArgumentParser(
        prog="python -m usgs_etl.load",
        description="Carga eventos limpios en SQLite y exporta CSVs analiticos.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Ruta al CSV limpio (por defecto: el mas reciente en data/processed).",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DB_PATH,
        help="Ruta a la base SQLite (por defecto: data/usgs_sismos.db).",
    )
    parser.add_argument(
        "--exports-dir",
        type=Path,
        default=EXPORTS_DIR,
        help="Carpeta destino para los CSV de Power BI (por defecto: data/exports).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Activa logs detallados (nivel DEBUG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI para la carga y exportacion."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        result = run_load(
            processed_csv=args.input,
            db_path=args.db_path,
            exports_dir=args.exports_dir,
        )
    except (FileNotFoundError, ValueError, sqlite3.Error) as exc:
        logger.error("Error en la carga a SQLite: %s", exc)
        return 1

    print(
        f"Run ID: {result.run_id} | Cargados/actualizados: {result.loaded_count} | "
        f"Total en BD: {result.total_in_db}"
    )
    for key, path in result.exports.items():
        print(f"{key}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
