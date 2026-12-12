"""Pruebas unitarias offline para la capa de carga SQLite y exportacion."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from usgs_etl.load import (
    connect,
    count_earthquakes,
    export_tables,
    finish_run,
    init_db,
    main,
    run_load,
    start_run,
    upsert_earthquakes,
)


def test_init_db_creates_tables_indexes_and_views(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    with closing(connect(db_path)) as conn:
        init_db(conn)
        rows = conn.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('table', 'index', 'view')"
        ).fetchall()

    objects = {(row["type"], row["name"]) for row in rows}
    assert ("table", "earthquakes") in objects
    assert ("table", "pipeline_runs") in objects
    assert ("index", "idx_earthquakes_time_utc") in objects
    assert ("index", "idx_earthquakes_magnitude") in objects
    assert ("index", "idx_earthquakes_mag_category") in objects
    assert ("view", "vw_daily_summary") in objects
    assert ("view", "vw_mag_category_summary") in objects
    assert ("view", "vw_top_events") in objects


def test_upsert_earthquakes_idempotent_and_conditional_on_updated_utc(
    tmp_path: Path,
    clean_sample_df: pd.DataFrame,
    fixed_now: datetime,
) -> None:
    db_path = tmp_path / "upsert.db"
    with closing(connect(db_path)) as conn:
        init_db(conn)
        upsert_earthquakes(conn, clean_sample_df, loaded_at=fixed_now)
        assert count_earthquakes(conn) == 4

        # Segunda carga identica no debe duplicar ni cambiar cantidad
        upsert_earthquakes(
            conn,
            clean_sample_df,
            loaded_at=fixed_now + timedelta(minutes=5),
        )
        assert count_earthquakes(conn) == 4

        # Actualizacion con updated_utc mas reciente si debe actualizar magnitud
        newer_df = clean_sample_df.iloc[[0]].copy()
        newer_df["updated_utc"] = "2026-12-11 23:00:00"
        newer_df["magnitude"] = 7.4
        upsert_earthquakes(conn, newer_df, loaded_at=fixed_now + timedelta(minutes=10))

        mag_after_newer = conn.execute(
            "SELECT magnitude FROM earthquakes WHERE event_id = ?",
            (newer_df.loc[0, "event_id"],),
        ).fetchone()[0]
        assert mag_after_newer == 7.4

        # Registro con updated_utc menor no debe sobrescribir
        older_df = clean_sample_df.iloc[[0]].copy()
        older_df["updated_utc"] = "2026-12-01 00:00:00"
        older_df["magnitude"] = 5.0
        upsert_earthquakes(conn, older_df, loaded_at=fixed_now + timedelta(minutes=15))

        mag_after_older = conn.execute(
            "SELECT magnitude FROM earthquakes WHERE event_id = ?",
            (older_df.loc[0, "event_id"],),
        ).fetchone()[0]
        assert mag_after_older == 7.4


def test_pipeline_runs_views_and_exports(
    tmp_path: Path,
    clean_sample_df: pd.DataFrame,
    fixed_now: datetime,
) -> None:
    db_path = tmp_path / "exports.db"
    exports_dir = tmp_path / "exports"

    with closing(connect(db_path)) as conn:
        init_db(conn)
        run_id = start_run(
            conn,
            started_at=fixed_now,
            region="chile",
            start_date="2026-12-04 12:00:00",
            end_date="2026-12-11 12:00:00",
            min_magnitude=2.5,
        )
        loaded = upsert_earthquakes(conn, clean_sample_df, loaded_at=fixed_now)
        finish_run(
            conn,
            run_id=run_id,
            status="success",
            finished_at=fixed_now + timedelta(seconds=2),
            raw_file="test.geojson",
            raw_count=4,
            valid_count=4,
            duplicate_count=0,
            discarded_count=0,
            loaded_count=loaded,
        )

        run_row = conn.execute(
            "SELECT * FROM pipeline_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        assert run_row["status"] == "success"
        assert run_row["loaded_count"] == 4

        daily = pd.read_sql_query("SELECT * FROM vw_daily_summary", conn)
        assert int(daily["event_count"].sum()) == 4

        categories = pd.read_sql_query("SELECT * FROM vw_mag_category_summary", conn)
        assert int(categories["event_count"].sum()) == 4

        exports = export_tables(conn, exports_dir=exports_dir)

    assert set(exports.keys()) == {
        "earthquakes_clean",
        "daily_summary",
        "mag_category_summary",
    }
    clean_csv = pd.read_csv(exports["earthquakes_clean"])
    daily_csv = pd.read_csv(exports["daily_summary"])
    cat_csv = pd.read_csv(exports["mag_category_summary"])
    assert len(clean_csv) == 4
    assert "event_date_chile" in daily_csv.columns
    assert "mag_category" in cat_csv.columns


def test_run_load_and_cli_from_processed_csv(
    tmp_path: Path,
    clean_sample_df: pd.DataFrame,
) -> None:
    csv_path = tmp_path / "processed" / "lote_limpio.csv"
    csv_path.parent.mkdir(parents=True)
    clean_sample_df.to_csv(csv_path, index=False, encoding="utf-8")

    db_path = tmp_path / "cli.db"
    exports_dir = tmp_path / "exports"

    result = run_load(
        processed_csv=csv_path,
        db_path=db_path,
        exports_dir=exports_dir,
    )
    assert result.loaded_count == 4
    assert result.total_in_db == 4

    exit_code = main(
        [
            "--input",
            str(csv_path),
            "--db-path",
            str(db_path),
            "--exports-dir",
            str(exports_dir),
        ]
    )
    assert exit_code == 0
    assert (
        main(
            [
                "--input",
                str(tmp_path / "no_existe.csv"),
                "--db-path",
                str(db_path),
                "--exports-dir",
                str(exports_dir),
            ]
        )
        == 1
    )
    assert datetime.now(UTC).year >= 2026
