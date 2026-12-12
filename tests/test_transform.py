"""Pruebas unitarias offline para la capa de transformacion."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from usgs_etl.config import EVENT_COLUMNS
from usgs_etl.transform import (
    categorize_depth,
    categorize_magnitude,
    clean_events,
    find_latest_raw_file,
    flatten_features,
    main,
    run_transform,
)


def test_flatten_features_columns_and_values(sample_geojson: dict) -> None:
    df = flatten_features(sample_geojson["features"])

    assert len(df) == 4
    assert list(df["event_id"]) == [
        "us7000cl01",
        "us7000cl02",
        "us7000cl03",
        "us7000cl04",
    ]
    assert df.loc[0, "mag"] == 7.1
    assert df.loc[0, "longitude"] == -71.8
    assert df.loc[0, "latitude"] == -33.0
    assert df.loc[0, "depth_km"] == 28.5


def test_clean_events_converts_utc_and_chile_time() -> None:
    epoch_ms = int(datetime(2026, 12, 10, 15, 0, 0, tzinfo=UTC).timestamp() * 1000)
    raw_df = flatten_features(
        [
            {
                "type": "Feature",
                "id": "ev1",
                "properties": {"time": epoch_ms, "updated": epoch_ms, "mag": 4.5},
                "geometry": {"type": "Point", "coordinates": [-71.0, -33.0, 20.0]},
            }
        ]
    )

    clean_df, metrics = clean_events(raw_df)

    assert metrics.valid_count == 1
    assert clean_df.loc[0, "time_utc"] == "2026-12-10 15:00:00"
    assert clean_df.loc[0, "time_chile"] == "2026-12-10 12:00:00"
    assert clean_df.loc[0, "updated_utc"] == "2026-12-10 15:00:00"


@pytest.mark.parametrize(
    ("mag", "expected"),
    [
        (None, "sin_dato"),
        (float("nan"), "sin_dato"),
        (1.9, "micro"),
        (2.0, "menor"),
        (3.99, "menor"),
        (4.0, "ligero"),
        (5.0, "moderado"),
        (6.0, "fuerte"),
        (7.0, "mayor"),
    ],
)
def test_categorize_magnitude_boundaries(mag: float | None, expected: str) -> None:
    assert categorize_magnitude(mag) == expected


@pytest.mark.parametrize(
    ("depth", "expected"),
    [
        (None, "sin_dato"),
        (69.9, "superficial"),
        (70.0, "intermedio"),
        (299.9, "intermedio"),
        (300.0, "profundo"),
    ],
)
def test_categorize_depth_boundaries(depth: float | None, expected: str) -> None:
    assert categorize_depth(depth) == expected


def test_clean_events_deduplicates_keeping_most_recent_updated() -> None:
    t_event = int(datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC).timestamp() * 1000)
    raw_df = flatten_features(
        [
            {
                "type": "Feature",
                "id": "dup1",
                "properties": {
                    "time": t_event,
                    "updated": t_event + 10_000,
                    "mag": 4.1,
                    "place": "Version vieja",
                },
                "geometry": {"type": "Point", "coordinates": [-71.0, -33.0, 15.0]},
            },
            {
                "type": "Feature",
                "id": "dup1",
                "properties": {
                    "time": t_event,
                    "updated": t_event + 60_000,
                    "mag": 4.4,
                    "place": "Version reciente",
                },
                "geometry": {"type": "Point", "coordinates": [-71.0, -33.0, 15.0]},
            },
        ]
    )

    clean_df, metrics = clean_events(raw_df)

    assert metrics.read_count == 2
    assert metrics.valid_count == 1
    assert metrics.duplicate_count == 1
    assert metrics.discarded_count == 0
    assert clean_df.loc[0, "magnitude"] == 4.4
    assert clean_df.loc[0, "place"] == "Version reciente"


def test_clean_events_discards_invalid_rows_with_exact_metrics() -> None:
    t_ok = int(datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC).timestamp() * 1000)
    raw_df = flatten_features(
        [
            {
                "type": "Feature",
                "id": "valid1",
                "properties": {"time": t_ok, "mag": 3.5},
                "geometry": {"type": "Point", "coordinates": [-70.5, -33.4, 10.0]},
            },
            {
                "type": "Feature",
                "id": "",
                "properties": {"time": t_ok, "mag": 3.0},
                "geometry": {"type": "Point", "coordinates": [-70.5, -33.4, 10.0]},
            },
            {
                "type": "Feature",
                "id": "no_time",
                "properties": {"time": None, "mag": 3.0},
                "geometry": {"type": "Point", "coordinates": [-70.5, -33.4, 10.0]},
            },
            {
                "type": "Feature",
                "id": "bad_lat",
                "properties": {"time": t_ok, "mag": 3.0},
                "geometry": {"type": "Point", "coordinates": [-70.5, 95.0, 10.0]},
            },
            {
                "type": "Feature",
                "id": "bad_lon",
                "properties": {"time": t_ok, "mag": 3.0},
                "geometry": {"type": "Point", "coordinates": [-200.0, -33.4, 10.0]},
            },
            {
                "type": "Feature",
                "id": "no_coords",
                "properties": {"time": t_ok, "mag": 3.0},
                "geometry": None,
            },
        ]
    )

    clean_df, metrics = clean_events(raw_df)

    assert metrics.read_count == 6
    assert metrics.valid_count == 1
    assert metrics.duplicate_count == 0
    assert metrics.discarded_count == 5
    assert (
        metrics.valid_count + metrics.duplicate_count + metrics.discarded_count
        == metrics.read_count
    )
    assert list(clean_df["event_id"]) == ["valid1"]


def test_clean_events_empty_features() -> None:
    raw_df = flatten_features([])
    clean_df, metrics = clean_events(raw_df)

    assert clean_df.empty
    assert list(clean_df.columns) == EVENT_COLUMNS
    assert metrics.read_count == 0
    assert metrics.valid_count == 0
    assert metrics.duplicate_count == 0
    assert metrics.discarded_count == 0


def test_run_transform_writes_csv_and_errors(
    tmp_path: Path,
    sample_geojson: dict,
) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    raw_dir.mkdir()

    with pytest.raises(FileNotFoundError):
        find_latest_raw_file(raw_dir)

    raw_file = raw_dir / "usgs_chile_test.geojson"
    raw_file.write_text(json.dumps(sample_geojson), encoding="utf-8")

    result = run_transform(raw_dir=raw_dir, processed_dir=processed_dir)
    assert result.output_path == processed_dir / "usgs_chile_test_limpio.csv"
    assert result.output_path.is_file()
    assert result.metrics.valid_count == 4

    bad_file = raw_dir / "invalido.geojson"
    bad_file.write_text("{no es json", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON valido"):
        run_transform(raw_path=bad_file, processed_dir=processed_dir)

    assert (
        main(
            [
                "--input",
                str(raw_file),
                "--processed-dir",
                str(processed_dir),
            ]
        )
        == 0
    )
    assert main(["--input", str(bad_file), "--processed-dir", str(processed_dir)]) == 1
