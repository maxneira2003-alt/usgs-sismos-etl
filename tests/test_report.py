"""Pruebas unitarias offline para la capa de generacion de reportes."""

from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from usgs_etl.load import connect, finish_run, init_db, start_run, upsert_earthquakes
from usgs_etl.report import _df_to_markdown, generate_report, main


def test_generate_report_with_data_creates_figures_md_and_html(
    tmp_path: Path,
    clean_sample_df: pd.DataFrame,
    fixed_now: datetime,
) -> None:
    db_path = tmp_path / "report.db"
    reports_dir = tmp_path / "reports"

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
            finished_at=fixed_now,
            raw_file="sample.geojson",
            raw_count=4,
            valid_count=4,
            duplicate_count=0,
            discarded_count=0,
            loaded_count=loaded,
        )

    result = generate_report(db_path=db_path, reports_dir=reports_dir)

    assert len(result.figures) == 3
    for fig_path in result.figures:
        assert fig_path.is_file()
        assert fig_path.read_bytes()[:4] == b"\x89PNG"

    md_text = result.markdown_path.read_text(encoding="utf-8")
    html_text = result.html_path.read_text(encoding="utf-8")

    assert "Top 10 sismos de mayor magnitud" in md_text
    assert "figures/sismos_diarios.png" in md_text
    assert "Valparaíso" in md_text

    assert html_text.startswith("<!DOCTYPE html>")
    assert '<img src="figures/sismos_diarios.png"' in html_text
    assert '<img src="figures/categorias_magnitud.png"' in html_text
    assert '<img src="figures/profundidad_vs_magnitud.png"' in html_text


def test_generate_report_with_empty_db_handles_zero_events(tmp_path: Path) -> None:
    db_path = tmp_path / "empty.db"
    reports_dir = tmp_path / "empty_reports"

    result = generate_report(db_path=db_path, reports_dir=reports_dir)

    assert len(result.figures) == 3
    for fig_path in result.figures:
        assert fig_path.is_file()
        assert fig_path.read_bytes()[:4] == b"\x89PNG"

    md_text = result.markdown_path.read_text(encoding="utf-8")
    html_text = result.html_path.read_text(encoding="utf-8")

    assert "Sin datos disponibles" in md_text
    assert "Total de eventos en base:** 0" in md_text
    assert html_text.startswith("<!DOCTYPE html>")


def test_df_to_markdown_escapes_pipes_and_cli_runs(tmp_path: Path) -> None:
    df = pd.DataFrame([{"lugar": "A | B", "mag": 4.2}, {"lugar": "C", "mag": None}])
    md = _df_to_markdown(df)

    assert "A \\| B" in md
    assert "| C | - |" in md
    assert _df_to_markdown(pd.DataFrame()) == "_Sin datos disponibles._"

    db_path = tmp_path / "cli.db"
    reports_dir = tmp_path / "cli_reports"
    assert main(["--db-path", str(db_path), "--reports-dir", str(reports_dir)]) == 0
