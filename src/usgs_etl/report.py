"""Capa de generacion de graficos y boletines en Markdown y HTML."""

import argparse
import html
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from usgs_etl.config import (
    DATETIME_FORMAT,
    DB_PATH,
    MAG_CATEGORY_ORDER,
    REPORTS_DIR,
)
from usgs_etl.extract import to_utc
from usgs_etl.load import connect, init_db

logger = logging.getLogger(__name__)

_FIGURE_FILES = {
    "daily": "sismos_diarios.png",
    "categories": "categorias_magnitud.png",
    "scatter": "profundidad_vs_magnitud.png",
}


@dataclass(frozen=True)
class ReportData:
    """Datos agregados desde SQLite para construir el reporte."""

    kpis: dict[str, Any]
    daily: pd.DataFrame
    categories: pd.DataFrame
    top_events: pd.DataFrame
    scatter: pd.DataFrame
    last_run: dict[str, Any] | None
    window: tuple[str | None, str | None]


@dataclass(frozen=True)
class ReportResult:
    """Rutas generadas al emitir el boletin y sus graficos."""

    markdown_path: Path
    html_path: Path
    figures: list[Path]


def fetch_report_data(conn: sqlite3.Connection) -> ReportData:
    """Consulta KPIs, vistas y ultima corrida desde la base SQLite."""
    kpi_row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_events,
            MAX(magnitude) AS max_magnitude,
            ROUND(AVG(magnitude), 2) AS avg_magnitude,
            ROUND(AVG(depth_km), 2) AS avg_depth_km,
            SUM(CASE WHEN magnitude >= 5.0 THEN 1 ELSE 0 END) AS events_mag_5_plus,
            SUM(CASE WHEN tsunami = 1 THEN 1 ELSE 0 END) AS tsunami_flags,
            MIN(time_utc) AS first_event_utc,
            MAX(time_utc) AS last_event_utc
        FROM earthquakes
        """
    ).fetchone()

    kpis: dict[str, Any] = {
        "total_events": int(kpi_row["total_events"]) if kpi_row else 0,
        "max_magnitude": kpi_row["max_magnitude"] if kpi_row else None,
        "avg_magnitude": kpi_row["avg_magnitude"] if kpi_row else None,
        "avg_depth_km": kpi_row["avg_depth_km"] if kpi_row else None,
        "events_mag_5_plus": int(kpi_row["events_mag_5_plus"] or 0) if kpi_row else 0,
        "tsunami_flags": int(kpi_row["tsunami_flags"] or 0) if kpi_row else 0,
        "first_event_utc": kpi_row["first_event_utc"] if kpi_row else None,
        "last_event_utc": kpi_row["last_event_utc"] if kpi_row else None,
    }

    daily = pd.read_sql_query("SELECT * FROM vw_daily_summary", conn)
    categories = pd.read_sql_query("SELECT * FROM vw_mag_category_summary", conn)
    top_events = pd.read_sql_query(
        """
        SELECT time_chile, magnitude, mag_type, place, depth_km, sig
        FROM vw_top_events
        LIMIT 10
        """,
        conn,
    )
    scatter = pd.read_sql_query(
        """
        SELECT depth_km, magnitude
        FROM earthquakes
        WHERE depth_km IS NOT NULL AND magnitude IS NOT NULL
        """,
        conn,
    )

    last_run_row = conn.execute(
        "SELECT * FROM pipeline_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    last_run = dict(last_run_row) if last_run_row is not None else None

    success_window_row = conn.execute(
        """
        SELECT start_date, end_date
        FROM pipeline_runs
        WHERE status = 'success'
          AND start_date IS NOT NULL
          AND end_date IS NOT NULL
        ORDER BY run_id DESC
        LIMIT 1
        """
    ).fetchone()

    if success_window_row is not None:
        window = (success_window_row["start_date"], success_window_row["end_date"])
    else:
        window = (kpis["first_event_utc"], kpis["last_event_utc"])

    return ReportData(
        kpis=kpis,
        daily=daily,
        categories=categories,
        top_events=top_events,
        scatter=scatter,
        last_run=last_run,
        window=window,
    )


def _save_figure(fig: Figure, output_path: Path) -> None:
    """Renderiza una figura usando backend Agg y la guarda en PNG."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    FigureCanvasAgg(fig)
    fig.savefig(output_path, dpi=110, bbox_inches="tight")


def _save_empty_figure(output_path: Path, title: str) -> None:
    """Genera un grafico informativo cuando no hay datos disponibles."""
    fig = Figure(figsize=(9, 4.5))
    ax = fig.add_subplot(111)
    ax.set_title(title)
    ax.text(
        0.5,
        0.5,
        "Sin datos disponibles",
        ha="center",
        va="center",
        fontsize=12,
        color="#555555",
        transform=ax.transAxes,
    )
    ax.set_xticks([])
    ax.set_yticks([])
    _save_figure(fig, output_path)


def _plot_daily_evolution(daily: pd.DataFrame, output_path: Path) -> None:
    """Genera grafico combinado de conteo diario y magnitud maxima."""
    title = "Evolucion diaria de sismos y magnitud maxima"
    if daily.empty:
        _save_empty_figure(output_path, title)
        return

    fig = Figure(figsize=(10, 5))
    ax1 = fig.add_subplot(111)
    dates = daily["event_date_chile"].astype(str)
    counts = daily["event_count"]

    ax1.bar(dates, counts, color="#2b6cb0", alpha=0.8, label="Cantidad de sismos")
    ax1.set_xlabel("Fecha (hora local Chile)")
    ax1.set_ylabel("Cantidad de sismos", color="#2b6cb0")
    ax1.tick_params(axis="x", rotation=45)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    if daily["max_magnitude"].notna().any():
        ax2 = ax1.twinx()
        ax2.plot(
            dates,
            daily["max_magnitude"],
            color="#c53030",
            marker="o",
            linewidth=2,
            label="Magnitud maxima",
        )
        ax2.set_ylabel("Magnitud maxima", color="#c53030")

    ax1.set_title(title)
    fig.tight_layout()
    _save_figure(fig, output_path)


def _plot_magnitude_categories(categories: pd.DataFrame, output_path: Path) -> None:
    """Genera grafico de barras por categoria de magnitud."""
    title = "Distribucion por categoria de magnitud"
    if categories.empty:
        _save_empty_figure(output_path, title)
        return

    order_map = {cat: idx for idx, cat in enumerate(MAG_CATEGORY_ORDER)}
    ordered = categories.copy()
    ordered["_order"] = ordered["mag_category"].map(
        lambda val: order_map.get(val, len(MAG_CATEGORY_ORDER))
    )
    ordered = ordered.sort_values("_order")

    fig = Figure(figsize=(9, 4.8))
    ax = fig.add_subplot(111)
    ax.bar(
        ordered["mag_category"].astype(str),
        ordered["event_count"],
        color="#2f855a",
        alpha=0.85,
    )
    ax.set_title(title)
    ax.set_xlabel("Categoria de magnitud")
    ax.set_ylabel("Cantidad de eventos")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    _save_figure(fig, output_path)


def _plot_depth_vs_magnitude(scatter: pd.DataFrame, output_path: Path) -> None:
    """Genera grafico de dispersion profundidad vs magnitud."""
    title = "Profundidad focal vs magnitud"
    if scatter.empty:
        _save_empty_figure(output_path, title)
        return

    fig = Figure(figsize=(9, 5))
    ax = fig.add_subplot(111)
    ax.scatter(
        scatter["magnitude"],
        scatter["depth_km"],
        alpha=0.7,
        color="#dd6b20",
        edgecolors="#7b341e",
        linewidths=0.5,
    )
    ax.invert_yaxis()
    ax.set_title(title)
    ax.set_xlabel("Magnitud")
    ax.set_ylabel("Profundidad (km)")
    ax.grid(True, linestyle="--", alpha=0.4)
    fig.tight_layout()
    _save_figure(fig, output_path)


def generate_figures(data: ReportData, figures_dir: Path) -> list[Path]:
    """Genera los tres graficos PNG del reporte en figures_dir."""
    figures_dir.mkdir(parents=True, exist_ok=True)
    daily_path = figures_dir / _FIGURE_FILES["daily"]
    cat_path = figures_dir / _FIGURE_FILES["categories"]
    scatter_path = figures_dir / _FIGURE_FILES["scatter"]

    _plot_daily_evolution(data.daily, daily_path)
    _plot_magnitude_categories(data.categories, cat_path)
    _plot_depth_vs_magnitude(data.scatter, scatter_path)
    return [daily_path, cat_path, scatter_path]


def _format_cell(value: Any) -> str:
    """Formatea un valor para tabla Markdown escapando separadores."""
    if value is None or pd.isna(value):
        return "-"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _df_to_markdown(df: pd.DataFrame) -> str:
    """Convierte un DataFrame a tabla Markdown sin dependencias externas."""
    if df.empty:
        return "_Sin datos disponibles._"

    headers = [str(col) for col in df.columns]
    header_line = "| " + " | ".join(headers) + " |"
    separator_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = [
        "| " + " | ".join(_format_cell(val) for val in row) + " |"
        for row in df.itertuples(index=False, name=None)
    ]
    return "\n".join([header_line, separator_line, *body_lines])


def _format_metric(value: Any, default: str = "-") -> str:
    """Formatea un valor escalar para visualizacion en el reporte."""
    if value is None or pd.isna(value):
        return default
    return str(value)


def build_markdown(
    data: ReportData,
    figure_names: dict[str, str],
    generated_at: datetime | None = None,
) -> str:
    """Construye el contenido del boletin sismico en Markdown."""
    gen_dt = to_utc(generated_at) if generated_at is not None else datetime.now(UTC)
    gen_str = gen_dt.strftime(DATETIME_FORMAT)
    win_start, win_end = data.window
    window_text = (
        f"{win_start} a {win_end} UTC"
        if win_start and win_end
        else "Sin ventana registrada"
    )

    kpis = data.kpis
    lines = [
        "# Boletín sísmico automático",
        "",
        f"- **Generado (UTC):** {gen_str}",
        f"- **Ventana analizada:** {window_text}",
        "",
        "## Indicadores principales (KPIs)",
        "",
        f"- **Total de eventos en base:** {kpis['total_events']}",
        f"- **Magnitud máxima:** {_format_metric(kpis['max_magnitude'])}",
        f"- **Magnitud promedio:** {_format_metric(kpis['avg_magnitude'])}",
        f"- **Profundidad promedio (km):** {_format_metric(kpis['avg_depth_km'])}",
        f"- **Eventos con magnitud >= 5.0:** {kpis['events_mag_5_plus']}",
        f"- **Alertas de tsunami registradas:** {kpis['tsunami_flags']}",
        "",
        "## Top 10 sismos de mayor magnitud",
        "",
        _df_to_markdown(data.top_events),
        "",
        "## Calidad de datos de la última corrida",
        "",
    ]

    if data.last_run is None:
        lines.append("_Sin corridas registradas en `pipeline_runs`._")
    else:
        run = data.last_run
        lines.extend(
            [
                f"- **Run ID:** {run.get('run_id')}",
                f"- **Estado:** {run.get('status')}",
                f"- **Región:** {_format_metric(run.get('region'))}",
                f"- **Archivo crudo:** {_format_metric(run.get('raw_file'))}",
                f"- **Leídos:** {_format_metric(run.get('raw_count'))}",
                f"- **Válidos:** {_format_metric(run.get('valid_count'))}",
                f"- **Duplicados descartados:** {_format_metric(run.get('duplicate_count'))}",
                f"- **Inválidos descartados:** {_format_metric(run.get('discarded_count'))}",
                f"- **Cargados/actualizados en SQLite:** {_format_metric(run.get('loaded_count'))}",
            ]
        )

    lines.extend(
        [
            "",
            "## Gráficos",
            "",
            "### Evolución diaria",
            f"![Evolución diaria](figures/{figure_names['daily']})",
            "",
            "### Distribución por categoría de magnitud",
            f"![Categorías de magnitud](figures/{figure_names['categories']})",
            "",
            "### Profundidad vs magnitud",
            f"![Profundidad vs magnitud](figures/{figure_names['scatter']})",
            "",
        ]
    )
    return "\n".join(lines)


def build_html(
    data: ReportData,
    figure_names: dict[str, str],
    generated_at: datetime | None = None,
) -> str:
    """Construye el contenido del boletin sismico en HTML autocontenido."""
    gen_dt = to_utc(generated_at) if generated_at is not None else datetime.now(UTC)
    gen_str = html.escape(gen_dt.strftime(DATETIME_FORMAT))
    win_start, win_end = data.window
    window_text = (
        f"{html.escape(str(win_start))} a {html.escape(str(win_end))} UTC"
        if win_start and win_end
        else "Sin ventana registrada"
    )

    kpis = data.kpis
    kpi_cards = [
        ("Total de eventos", str(kpis["total_events"])),
        ("Magnitud máxima", _format_metric(kpis["max_magnitude"])),
        ("Magnitud promedio", _format_metric(kpis["avg_magnitude"])),
        ("Profundidad prom. (km)", _format_metric(kpis["avg_depth_km"])),
        ("Eventos mag >= 5.0", str(kpis["events_mag_5_plus"])),
        ("Alertas tsunami", str(kpis["tsunami_flags"])),
    ]
    cards_html = "\n".join(
        f'<div class="card"><span class="label">{html.escape(label)}</span>'
        f'<span class="value">{html.escape(val)}</span></div>'
        for label, val in kpi_cards
    )

    if data.top_events.empty:
        top_table_html = "<p><em>Sin datos disponibles.</em></p>"
    else:
        top_table_html = data.top_events.to_html(
            index=False,
            escape=True,
            na_rep="-",
            border=0,
            classes="tabla",
        )

    if data.last_run is None:
        run_html = "<p><em>Sin corridas registradas en pipeline_runs.</em></p>"
    else:
        run = data.last_run
        run_items = [
            ("Run ID", _format_metric(run.get("run_id"))),
            ("Estado", _format_metric(run.get("status"))),
            ("Región", _format_metric(run.get("region"))),
            ("Archivo crudo", _format_metric(run.get("raw_file"))),
            ("Leídos", _format_metric(run.get("raw_count"))),
            ("Válidos", _format_metric(run.get("valid_count"))),
            ("Duplicados", _format_metric(run.get("duplicate_count"))),
            ("Descartados", _format_metric(run.get("discarded_count"))),
            ("Cargados", _format_metric(run.get("loaded_count"))),
        ]
        run_html = (
            "<ul>"
            + "".join(
                f"<li><strong>{html.escape(k)}:</strong> {html.escape(v)}</li>"
                for k, v in run_items
            )
            + "</ul>"
        )

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Boletín sísmico automático</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      max-width: 1000px;
      margin: 2rem auto;
      padding: 0 1rem;
      color: #1a202c;
      background: #f7fafc;
      line-height: 1.5;
    }}
    h1, h2 {{ color: #2d3748; }}
    .meta {{ color: #4a5568; margin-bottom: 1.5rem; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 0.75rem;
      margin-bottom: 2rem;
    }}
    .card {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 6px;
      padding: 0.85rem;
    }}
    .label {{ display: block; font-size: 0.8rem; color: #718096; }}
    .value {{ font-size: 1.35rem; font-weight: 700; color: #2b6cb0; }}
    .tabla {{
      width: 100%;
      border-collapse: collapse;
      background: #ffffff;
      margin-bottom: 2rem;
      font-size: 0.9rem;
    }}
    .tabla th, .tabla td {{
      border: 1px solid #e2e8f0;
      padding: 0.5rem 0.65rem;
      text-align: left;
    }}
    .tabla th {{ background: #edf2f7; }}
    .tabla tr:nth-child(even) {{ background: #f8fafc; }}
    .figuras img {{
      max-width: 100%;
      height: auto;
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 6px;
      margin-bottom: 1.5rem;
      display: block;
    }}
  </style>
</head>
<body>
  <h1>Boletín sísmico automático</h1>
  <p class="meta">
    <strong>Generado (UTC):</strong> {gen_str}<br>
    <strong>Ventana analizada:</strong> {window_text}
  </p>

  <h2>Indicadores principales (KPIs)</h2>
  <div class="grid">
    {cards_html}
  </div>

  <h2>Top 10 sismos de mayor magnitud</h2>
  {top_table_html}

  <h2>Calidad de datos de la última corrida</h2>
  {run_html}

  <h2>Gráficos</h2>
  <div class="figuras">
    <h3>Evolución diaria</h3>
    <img src="figures/{html.escape(figure_names["daily"])}" alt="Evolución diaria">
    <h3>Distribución por categoría de magnitud</h3>
    <img src="figures/{html.escape(figure_names["categories"])}" alt="Categorías de magnitud">
    <h3>Profundidad vs magnitud</h3>
    <img src="figures/{html.escape(figure_names["scatter"])}" alt="Profundidad vs magnitud">
  </div>
</body>
</html>
"""


def generate_report(
    db_path: str | Path = DB_PATH,
    reports_dir: str | Path = REPORTS_DIR,
) -> ReportResult:
    """Lee SQLite y genera graficos PNG mas reportes en Markdown y HTML."""
    with closing(connect(db_path)) as conn:
        init_db(conn)
        data = fetch_report_data(conn)

    target_dir = Path(reports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    figures = generate_figures(data, target_dir / "figures")

    generated_at = datetime.now(UTC)
    md_content = build_markdown(data, _FIGURE_FILES, generated_at=generated_at)
    html_content = build_html(data, _FIGURE_FILES, generated_at=generated_at)

    md_path = target_dir / "reporte_sismos.md"
    html_path = target_dir / "reporte_sismos.html"
    md_path.write_text(md_content, encoding="utf-8")
    html_path.write_text(html_content, encoding="utf-8")

    logger.info("Reportes generados en %s y %s", md_path, html_path)
    return ReportResult(
        markdown_path=md_path,
        html_path=html_path,
        figures=figures,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    """Construye el parser de linea de comandos para el generador de reportes."""
    parser = argparse.ArgumentParser(
        prog="python -m usgs_etl.report",
        description="Genera graficos PNG y boletin sismico en Markdown y HTML.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DB_PATH,
        help="Ruta a la base SQLite (por defecto: data/usgs_sismos.db).",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=REPORTS_DIR,
        help="Carpeta destino de los reportes (por defecto: reports).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Activa logs detallados (nivel DEBUG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI para generar el reporte sismico."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        result = generate_report(db_path=args.db_path, reports_dir=args.reports_dir)
    except (OSError, sqlite3.Error, ValueError) as exc:
        logger.error("Error al generar el reporte: %s", exc)
        return 1

    print(result.markdown_path)
    print(result.html_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
