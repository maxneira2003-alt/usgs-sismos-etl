"""Pruebas unitarias offline para el dashboard, placas tectonicas y lanzador."""

import importlib.util
import json
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

from usgs_etl.config import PROJECT_ROOT, TECTONIC_PLATES_PATH
from usgs_etl.dashboard_data import (
    BASEMAP_STYLES,
    build_category_chart,
    build_daily_chart,
    build_depth_mag_chart,
    build_seismic_map_deck,
    compute_kpis,
    filter_earthquakes,
    get_color_legend,
    load_dashboard_frames,
    load_tectonic_plates,
    prepare_map_points,
)
from usgs_etl.load import connect, init_db, upsert_earthquakes


def test_load_dashboard_frames_with_data_and_empty(
    tmp_path: Path,
    clean_sample_df: pd.DataFrame,
    fixed_now: datetime,
) -> None:
    empty_db = tmp_path / "empty.db"
    empty_data = load_dashboard_frames(empty_db)
    assert empty_data.earthquakes.empty
    assert empty_data.runs.empty

    db_path = tmp_path / "filled.db"
    with closing(connect(db_path)) as conn:
        init_db(conn)
        upsert_earthquakes(conn, clean_sample_df, loaded_at=fixed_now)

    data = load_dashboard_frames(db_path)
    assert len(data.earthquakes) == 4
    assert "event_date_chile" in data.earthquakes.columns


def test_filter_earthquakes_combinations(clean_sample_df: pd.DataFrame) -> None:
    by_mag = filter_earthquakes(clean_sample_df, min_mag=5.0)
    assert len(by_mag) == 2
    assert (by_mag["magnitude"] >= 5.0).all()

    by_place = filter_earthquakes(clean_sample_df, search_place="valparaíso")
    assert len(by_place) == 1
    assert by_place.loc[0, "event_id"] == "us7000cl01"

    by_date = filter_earthquakes(
        clean_sample_df,
        date_start=date(2026, 12, 10),
        date_end=date(2026, 12, 10),
    )
    assert len(by_date) == 2

    by_cat = filter_earthquakes(
        clean_sample_df,
        mag_categories=["ligero"],
        depth_categories=["profundo"],
    )
    assert len(by_cat) == 1
    assert by_cat.loc[0, "event_id"] == "us7000cl03"

    empty_res = filter_earthquakes(pd.DataFrame(columns=clean_sample_df.columns))
    assert empty_res.empty


def test_compute_kpis_with_data_and_empty(clean_sample_df: pd.DataFrame) -> None:
    kpis = compute_kpis(clean_sample_df)
    assert kpis["total_events"] == 4
    assert kpis["max_magnitude"] == 7.1
    assert kpis["events_mag_5_plus"] == 2
    assert kpis["tsunami_flags"] == 1
    assert kpis["deepest_km"] == 320.0
    assert "Valparaíso" in kpis["strongest_place"]

    empty_kpis = compute_kpis(pd.DataFrame())
    assert empty_kpis["total_events"] == 0
    assert empty_kpis["max_magnitude"] is None
    assert empty_kpis["strongest_place"] is None


def test_color_legends_for_magnitude_and_depth() -> None:
    mag_legend = get_color_legend("magnitude")
    depth_legend = get_color_legend("depth")

    assert len(mag_legend) == 7
    assert {item["label"] for item in mag_legend} >= {"Micro", "Menor", "Mayor"}
    assert len(depth_legend) == 4
    assert {item["label"] for item in depth_legend} >= {
        "Superficial",
        "Intermedio",
        "Profundo",
    }


def test_load_tectonic_plates_and_filter_by_name(tmp_path: Path) -> None:
    all_plates = load_tectonic_plates(TECTONIC_PLATES_PATH)
    assert len(all_plates.geojson["features"]) >= 50
    assert "Placa de Nazca" in all_plates.all_plate_names
    assert "Placa Sudamericana" in all_plates.all_plate_names
    assert not all_plates.labels_df.empty

    subset = load_tectonic_plates(
        TECTONIC_PLATES_PATH,
        selected_plates=["Placa de Nazca", "Placa Sudamericana"],
    )
    legend_names = [item["name"] for item in subset.legend]
    assert legend_names == ["Placa de Nazca", "Placa Sudamericana"]
    assert set(subset.labels_df["plate_name"]) == {
        "Placa de Nazca",
        "Placa Sudamericana",
    }

    missing = load_tectonic_plates(tmp_path / "no_existe.geojson")
    assert missing.geojson["features"] == []
    assert missing.legend == []


@pytest.mark.parametrize("color_by", ["magnitude", "depth"])
def test_prepare_map_points_and_deck_with_plates_no_columns(
    clean_sample_df: pd.DataFrame,
    color_by: str,
) -> None:
    points = prepare_map_points(clean_sample_df, color_by=color_by)
    assert len(points) == 4
    assert (points["core_radius_m"] > 0).all()
    assert (points["halo_radius_m"] > points["core_radius_m"]).all()
    assert {"color_r", "color_g", "color_b", "color_a"}.issubset(points.columns)

    plates = load_tectonic_plates(
        TECTONIC_PLATES_PATH,
        selected_plates=["Placa de Nazca", "Placa Sudamericana"],
    )

    for basemap, expected_url in BASEMAP_STYLES.items():
        deck = build_seismic_map_deck(
            points,
            basemap=basemap,
            pitch=15.0,
            plates_data=plates,
            show_plate_labels=True,
        )
        parsed = json.loads(deck.to_json())
        layer_types = [layer["@@type"] for layer in parsed["layers"]]
        assert "ColumnLayer" not in layer_types
        assert layer_types == [
            "GeoJsonLayer",
            "TextLayer",
            "ScatterplotLayer",
            "ScatterplotLayer",
        ]
        assert parsed["initialViewState"]["pitch"] == 15.0
        assert parsed["mapStyle"] == expected_url


def test_build_seismic_map_deck_empty_dataframe() -> None:
    empty_points = prepare_map_points(pd.DataFrame())
    deck = build_seismic_map_deck(empty_points)
    parsed = json.loads(deck.to_json())
    assert parsed["layers"] == []
    assert isinstance(parsed["mapStyle"], str)


def test_plotly_charts_with_data_and_empty(clean_sample_df: pd.DataFrame) -> None:
    for builder in (
        build_daily_chart,
        build_category_chart,
        build_depth_mag_chart,
    ):
        fig_data = builder(clean_sample_df)
        assert len(fig_data.data) >= 1

        fig_empty = builder(pd.DataFrame(columns=clean_sample_df.columns))
        assert len(fig_empty.data) == 0


def test_run_dashboard_launcher_command() -> None:
    launcher_path = PROJECT_ROOT / "run_dashboard.py"
    spec = importlib.util.spec_from_file_location("run_dashboard", launcher_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    cmd = module.build_streamlit_command(port=8505)
    assert "streamlit" in cmd
    assert "8505" in cmd
    assert "--server.headless" in cmd
    assert "true" in cmd
