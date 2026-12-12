"""Pruebas unitarias offline para la capa de extraccion de USGS."""

import argparse
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from usgs_etl.config import DEFAULT_TIMEOUT, REGION_PRESETS, USGS_API_URL
from usgs_etl.extract import (
    ApiRequestError,
    InvalidGeoJSONError,
    build_query_params,
    main,
    parse_datetime_arg,
    resolve_date_range,
    run_extraction,
)


def _sample_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "metadata": {"count": 1, "title": "USGS Earthquakes"},
        "features": [
            {
                "type": "Feature",
                "id": "us7000test",
                "properties": {"mag": 5.1, "place": "Coquimbo, Chile"},
                "geometry": {"type": "Point", "coordinates": [-71.3, -29.9, 25.0]},
            }
        ],
    }


def test_run_extraction_success_creates_dir_and_raw_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
    make_response,
) -> None:
    payload = _sample_geojson()
    mock_get = Mock(return_value=make_response(status_code=200, json_data=payload))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    target_dir = tmp_path / "raw"
    assert not target_dir.exists()

    saved_path = run_extraction(
        region="chile",
        min_magnitude=4.5,
        now=fixed_now,
        output_dir=target_dir,
    )

    expected_name = (
        "usgs_chile_20261204T120000Z_20261211T120000Z_ext20261211T120000Z.geojson"
    )
    assert saved_path == target_dir / expected_name
    assert saved_path.is_file()
    assert json.loads(saved_path.read_text(encoding="utf-8")) == payload

    mock_get.assert_called_once()
    call_args, call_kwargs = mock_get.call_args
    assert call_args[0] == USGS_API_URL
    assert call_kwargs["timeout"] == DEFAULT_TIMEOUT
    params = call_kwargs["params"]
    chile_bbox = REGION_PRESETS["chile"]
    assert chile_bbox is not None
    assert params == {
        "format": "geojson",
        "starttime": "2026-12-04T12:00:00",
        "endtime": "2026-12-11T12:00:00",
        "orderby": "time",
        "minmagnitude": 4.5,
        "minlatitude": chile_bbox.min_latitude,
        "maxlatitude": chile_bbox.max_latitude,
        "minlongitude": chile_bbox.min_longitude,
        "maxlongitude": chile_bbox.max_longitude,
    }


def test_resolve_date_range_defaults_and_utc_normalization(
    fixed_now: datetime,
) -> None:
    start_default, end_default = resolve_date_range(now=fixed_now)
    assert end_default == fixed_now
    assert start_default == fixed_now - timedelta(days=7)
    assert start_default.tzinfo == UTC
    assert end_default.tzinfo == UTC

    naive_start = datetime(2026, 12, 1, 10, 0, 0, 500000)
    cl_tz = timezone(timedelta(hours=-3))
    aware_end = datetime(2026, 12, 2, 7, 0, 0, tzinfo=cl_tz)
    start_norm, end_norm = resolve_date_range(start=naive_start, end=aware_end)

    assert start_norm == datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    assert end_norm == datetime(2026, 12, 2, 10, 0, 0, tzinfo=UTC)


def test_build_query_params_global_has_no_bbox(fixed_now: datetime) -> None:
    start = fixed_now - timedelta(days=1)
    params = build_query_params(start=start, end=fixed_now, region="global")

    assert params == {
        "format": "geojson",
        "starttime": "2026-12-10T12:00:00",
        "endtime": "2026-12-11T12:00:00",
        "orderby": "time",
    }
    for key in ("minlatitude", "maxlatitude", "minlongitude", "maxlongitude"):
        assert key not in params


def test_run_extraction_timeout_raises_api_error_without_creating_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
) -> None:
    mock_get = Mock(side_effect=requests.Timeout("Tiempo agotado"))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(ApiRequestError, match="Timeout"):
        run_extraction(now=fixed_now, output_dir=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_run_extraction_connection_error_raises_api_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
) -> None:
    mock_get = Mock(side_effect=requests.ConnectionError("Sin conexion"))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(ApiRequestError, match="Error de red"):
        run_extraction(now=fixed_now, output_dir=tmp_path)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("status_code", [400, 500])
def test_run_extraction_http_error_raises_api_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
    make_response,
    status_code: int,
) -> None:
    mock_get = Mock(
        return_value=make_response(status_code=status_code, text="Bad request / Error")
    )
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(ApiRequestError, match=str(status_code)):
        run_extraction(now=fixed_now, output_dir=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_run_extraction_invalid_json_raises_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
    make_response,
) -> None:
    mock_get = Mock(
        return_value=make_response(
            status_code=200,
            json_exc=ValueError("Expecting value"),
        )
    )
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(InvalidGeoJSONError, match="JSON valido"):
        run_extraction(now=fixed_now, output_dir=tmp_path)


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"type": "FeatureCollection"},
        {"type": "FeatureCollection", "features": "no-es-lista"},
        {"type": "Feature", "features": []},
        ["no-es-dict"],
    ],
)
def test_run_extraction_incomplete_geojson_raises_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
    make_response,
    bad_payload: object,
) -> None:
    mock_get = Mock(return_value=make_response(status_code=200, json_data=bad_payload))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(InvalidGeoJSONError):
        run_extraction(now=fixed_now, output_dir=tmp_path)


def test_invalid_parameters_fail_before_network_call(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fixed_now: datetime,
) -> None:
    mock_get = Mock()
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    with pytest.raises(ValueError, match="anterior"):
        run_extraction(
            start=fixed_now,
            end=fixed_now - timedelta(days=1),
            output_dir=tmp_path,
        )

    with pytest.raises(ValueError, match="anterior"):
        run_extraction(start=fixed_now, end=fixed_now, output_dir=tmp_path)

    with pytest.raises(ValueError, match="days"):
        run_extraction(days=0, now=fixed_now, output_dir=tmp_path)

    with pytest.raises(ValueError, match="Region"):
        run_extraction(region="marte", now=fixed_now, output_dir=tmp_path)

    with pytest.raises(ValueError, match="magnitud"):
        run_extraction(min_magnitude=11.0, now=fixed_now, output_dir=tmp_path)

    with pytest.raises(ValueError, match="timeout"):
        run_extraction(timeout=0, now=fixed_now, output_dir=tmp_path)

    mock_get.assert_not_called()


def test_cli_main_success_and_error_exit_codes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make_response,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_get = Mock(
        return_value=make_response(status_code=200, json_data=_sample_geojson())
    )
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_get)

    exit_ok = main(["--output-dir", str(tmp_path), "--region", "chile"])
    captured = capsys.readouterr()

    assert exit_ok == 0
    created_files = list(tmp_path.glob("usgs_chile_*.geojson"))
    assert len(created_files) == 1
    assert str(created_files[0]) in captured.out

    mock_timeout = Mock(side_effect=requests.Timeout("Timeout CLI"))
    monkeypatch.setattr("usgs_etl.extract.requests.get", mock_timeout)
    assert main(["--output-dir", str(tmp_path)]) == 1

    assert (
        main(
            [
                "--output-dir",
                str(tmp_path),
                "--start",
                "2026-12-10",
                "--end",
                "2026-12-01",
            ]
        )
        == 1
    )

    with pytest.raises(argparse.ArgumentTypeError):
        parse_datetime_arg("no-es-fecha")
