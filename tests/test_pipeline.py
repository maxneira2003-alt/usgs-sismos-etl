"""Pruebas integrales offline del orquestador del pipeline ETL."""

from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

import usgs_etl.pipeline as pipeline_mod
from usgs_etl.extract import ApiRequestError
from usgs_etl.load import connect
from usgs_etl.pipeline import main, run_pipeline


def test_run_pipeline_end_to_end_and_idempotency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sample_geojson: dict,
    fixed_now: datetime,
    make_response,
) -> None:
    mock_get = Mock(
        side_effect=[
            make_response(status_code=200, json_data=sample_geojson),
            make_response(status_code=200, json_data=sample_geojson),
        ]
    )
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    db_path = tmp_path / "usgs_sismos.db"
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    exports_dir = tmp_path / "exports"
    reports_dir = tmp_path / "reports"

    first = run_pipeline(
        days=7,
        region="chile",
        min_magnitude=2.5,
        db_path=db_path,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        exports_dir=exports_dir,
        reports_dir=reports_dir,
        now=fixed_now,
    )

    assert first.run_id == 1
    assert first.metrics.valid_count == 4
    assert first.total_in_db == 4
    assert first.raw_path.is_file()
    assert first.processed_path.is_file()
    assert len(first.exports) == 3
    assert first.report.markdown_path.is_file()
    assert first.report.html_path.is_file()
    assert len(first.report.figures) == 3

    second = run_pipeline(
        days=7,
        region="chile",
        min_magnitude=2.5,
        db_path=db_path,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        exports_dir=exports_dir,
        reports_dir=reports_dir,
        now=fixed_now,
    )

    assert second.run_id == 2
    assert second.total_in_db == 4

    with closing(connect(db_path)) as conn:
        eq_count = conn.execute("SELECT COUNT(*) FROM earthquakes").fetchone()[0]
        runs = conn.execute(
            "SELECT run_id, status FROM pipeline_runs ORDER BY run_id ASC"
        ).fetchall()

    assert eq_count == 4
    assert [(r["run_id"], r["status"]) for r in runs] == [
        (1, "success"),
        (2, "success"),
    ]


def test_run_pipeline_records_failed_run_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
) -> None:
    mock_get = Mock(side_effect=requests.Timeout("Timeout de prueba"))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    db_path = tmp_path / "fail.db"
    with pytest.raises(ApiRequestError):
        run_pipeline(
            db_path=db_path,
            raw_dir=tmp_path / "raw",
            processed_dir=tmp_path / "processed",
            exports_dir=tmp_path / "exports",
            reports_dir=tmp_path / "reports",
            now=fixed_now,
        )

    with closing(connect(db_path)) as conn:
        row = conn.execute("SELECT status, error_message FROM pipeline_runs").fetchone()

    assert row["status"] == "failed"
    assert "Timeout" in row["error_message"]


def test_pipeline_cli_main_exit_codes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    sample_geojson: dict,
    make_response,
) -> None:
    monkeypatch.setattr(pipeline_mod, "RAW_DATA_DIR", tmp_path / "raw")
    monkeypatch.setattr(pipeline_mod, "PROCESSED_DATA_DIR", tmp_path / "processed")
    monkeypatch.setattr(pipeline_mod, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr(pipeline_mod, "REPORTS_DIR", tmp_path / "reports")

    db_path = tmp_path / "cli.db"
    monkeypatch.setattr(
        "usgs_etl.extract.requests.get",
        Mock(return_value=make_response(status_code=200, json_data=sample_geojson)),
    )
    assert (
        main(["--db-path", str(db_path), "--region", "chile", "--min-mag", "2.5"]) == 0
    )

    monkeypatch.setattr(
        "usgs_etl.extract.requests.get",
        Mock(side_effect=requests.Timeout("Timeout CLI")),
    )
    assert main(["--db-path", str(db_path)]) == 1
