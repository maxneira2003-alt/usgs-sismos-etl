"""Aplicacion web interactiva en Streamlit para el pipeline ETL de sismos USGS."""

import html
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

# Permite ejecutar con `streamlit run src/usgs_etl/dashboard.py` sin PYTHONPATH previo
_SRC_DIR = Path(__file__).resolve().parents[1]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from usgs_etl.config import (
    DB_PATH,
    DEFAULT_DAYS,
    MAG_CATEGORY_ORDER,
    PIPELINE_DEFAULT_REGION,
    REGION_PRESETS,
    TECTONIC_PLATES_PATH,
)
from usgs_etl.dashboard_data import (
    BASEMAP_LABELS,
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
from usgs_etl.extract import ExtractionError
from usgs_etl.pipeline import run_pipeline

st.set_page_config(
    page_title="Monitor Sísmico USGS — Dashboard Interactivo",
    page_icon="🌎",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _resolve_db_path() -> Path:
    env_path = os.environ.get("USGS_ETL_DB_PATH")
    return Path(env_path) if env_path else DB_PATH


@st.cache_data(ttl=300, show_spinner=False)
def _cached_load(db_path_str: str):
    return load_dashboard_frames(Path(db_path_str))


@st.cache_data(show_spinner=False)
def _cached_all_plate_names(plates_path_str: str) -> list[str]:
    return load_tectonic_plates(Path(plates_path_str)).all_plate_names


@st.cache_data(show_spinner=False)
def _cached_plates(plates_path_str: str, selected_tuple: tuple[str, ...] | None):
    selected = list(selected_tuple) if selected_tuple is not None else None
    return load_tectonic_plates(Path(plates_path_str), selected_plates=selected)


def _fmt_metric(value: object, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"{value}{suffix}"


def _render_point_legend(color_by: str) -> None:
    """Renderiza la leyenda visual con el significado de cada color de punto."""
    title = (
        "Significado de colores — Magnitud"
        if color_by == "magnitude"
        else "Significado de colores — Profundidad focal"
    )
    items = get_color_legend(color_by)
    pills = "".join(
        (
            "<span style='display:inline-flex;align-items:center;gap:6px;"
            "padding:4px 10px;border-radius:999px;border:1px solid rgba(148,163,184,0.35);"
            "background:rgba(15,23,42,0.55);font-size:13px;margin:3px 6px 3px 0'>"
            f"<span style='width:12px;height:12px;border-radius:50%;"
            f"background:{html.escape(item['hex'])};border:1.5px solid #ffffff;"
            "display:inline-block'></span>"
            f"<strong>{html.escape(item['label'])}</strong> "
            f"<span style='opacity:0.8'>({html.escape(item['range'])})</span>"
            "</span>"
        )
        for item in items
    )
    st.markdown(
        f"<div style='margin:6px 0 10px 0'>"
        f"<div style='font-size:13px;font-weight:600;margin-bottom:4px'>{title}</div>"
        f"<div style='display:flex;flex-wrap:wrap;align-items:center'>{pills}</div>"
        "</div>",
        unsafe_allow_html=True,
    )


def _render_plate_legend(legend: list[dict[str, str]]) -> None:
    """Muestra las placas tectonicas activas con su color de borde asignado."""
    if not legend:
        return
    pills = "".join(
        (
            "<span style='display:inline-flex;align-items:center;gap:6px;"
            "padding:3px 9px;border-radius:6px;border:1px solid rgba(148,163,184,0.3);"
            "background:rgba(15,23,42,0.45);font-size:12px;margin:2px 5px 2px 0'>"
            f"<span style='width:14px;height:3px;border-radius:2px;"
            f"background:{html.escape(item['hex'])};display:inline-block'></span>"
            f"{html.escape(item['name'])}"
            "</span>"
        )
        for item in legend
    )
    with st.expander(
        f"Leyenda de placas tectónicas ({len(legend)} activas)",
        expanded=len(legend) <= 12,
    ):
        st.markdown(
            f"<div style='display:flex;flex-wrap:wrap;align-items:center'>{pills}</div>",
            unsafe_allow_html=True,
        )


def _render_sidebar(db_path: Path, earthquakes_df: pd.DataFrame) -> dict:
    """Construye los controles de actualizacion en vivo y filtros en la barra lateral."""
    st.sidebar.header("Actualización en vivo (USGS)")
    region_options = list(REGION_PRESETS)
    default_region_idx = (
        region_options.index(PIPELINE_DEFAULT_REGION)
        if PIPELINE_DEFAULT_REGION in region_options
        else 0
    )

    fetch_region = st.sidebar.selectbox(
        "Región a consultar",
        options=region_options,
        index=default_region_idx,
        help="Chile, Sudamérica o Global.",
    )
    fetch_days = st.sidebar.slider(
        "Ventana (últimos días UTC)",
        min_value=1,
        max_value=60,
        value=DEFAULT_DAYS,
    )
    fetch_min_mag = st.sidebar.slider(
        "Magnitud mínima de consulta",
        min_value=0.0,
        max_value=7.5,
        value=2.5,
        step=0.5,
    )

    col_btn1, col_btn2 = st.sidebar.columns(2)
    refresh_usgs = col_btn1.button(
        "Actualizar USGS",
        type="primary",
        width="stretch",
        help="Ejecuta el pipeline completo contra USGS y refresca SQLite.",
    )
    reload_local = col_btn2.button(
        "Recargar BD",
        width="stretch",
        help="Vuelve a leer SQLite sin llamar a la API de USGS.",
    )

    if refresh_usgs:
        with st.spinner("Consultando USGS y actualizando base SQLite..."):
            try:
                result = run_pipeline(
                    days=fetch_days,
                    region=fetch_region,
                    min_magnitude=fetch_min_mag,
                    db_path=db_path,
                )
            except (ExtractionError, ValueError, OSError, sqlite3.Error) as exc:
                st.sidebar.error(f"Error al actualizar: {exc}")
            else:
                _cached_load.clear()
                st.session_state["last_refresh_msg"] = (
                    f"Actualización completada (Run #{result.run_id}): "
                    f"{result.metrics.valid_count} eventos válidos procesados · "
                    f"{result.total_in_db} eventos acumulados en SQLite."
                )
                st.rerun()

    if reload_local:
        _cached_load.clear()
        st.rerun()

    st.sidebar.divider()
    st.sidebar.header("Filtros de exploración")

    filters: dict = {
        "date_start": None,
        "date_end": None,
        "min_mag": None,
        "max_mag": None,
        "mag_categories": None,
        "depth_categories": None,
        "search_place": "",
    }

    if earthquakes_df.empty:
        st.sidebar.info("Aún no hay sismos en la base. Presioná 'Actualizar USGS'.")
        return filters

    valid_dates = sorted(
        d for d in earthquakes_df["event_date_chile"].dropna().unique() if len(d) == 10
    )
    if valid_dates:
        min_date = date.fromisoformat(valid_dates[0])
        max_date = date.fromisoformat(valid_dates[-1])
        selected_dates = st.sidebar.date_input(
            "Rango de fechas (hora Chile)",
            value=(min_date, max_date),
            min_value=min_date,
            max_value=max_date,
        )
        if isinstance(selected_dates, tuple) and len(selected_dates) == 2:
            filters["date_start"], filters["date_end"] = selected_dates
        elif isinstance(selected_dates, date):
            filters["date_start"] = selected_dates
            filters["date_end"] = selected_dates

    mag_series = pd.to_numeric(earthquakes_df["magnitude"], errors="coerce").dropna()
    if not mag_series.empty:
        mag_low = float(mag_series.min())
        mag_high = float(mag_series.max())
        if mag_low < mag_high:
            sel_min, sel_max = st.sidebar.slider(
                "Rango de magnitud",
                min_value=round(mag_low, 1),
                max_value=round(mag_high, 1),
                value=(round(mag_low, 1), round(mag_high, 1)),
                step=0.1,
            )
            if sel_min > round(mag_low, 1):
                filters["min_mag"] = sel_min
            if sel_max < round(mag_high, 1):
                filters["max_mag"] = sel_max

    avail_mag_cats = [
        c
        for c in MAG_CATEGORY_ORDER
        if c in set(earthquakes_df["mag_category"].dropna())
    ]
    if avail_mag_cats:
        filters["mag_categories"] = st.sidebar.multiselect(
            "Categoría de magnitud",
            options=avail_mag_cats,
            default=avail_mag_cats,
        )

    avail_depth_cats = sorted(earthquakes_df["depth_category"].dropna().unique())
    if avail_depth_cats:
        filters["depth_categories"] = st.sidebar.multiselect(
            "Categoría de profundidad",
            options=avail_depth_cats,
            default=avail_depth_cats,
        )

    filters["search_place"] = st.sidebar.text_input(
        "Buscar por localidad",
        placeholder="Ej. Calama, Chile, Peru...",
    )
    return filters


def render_app() -> None:
    """Renderiza el dashboard completo en Streamlit."""
    db_path = _resolve_db_path()
    data = _cached_load(str(db_path))

    filters = _render_sidebar(db_path, data.earthquakes)
    filtered_df = filter_earthquakes(data.earthquakes, **filters)
    kpis = compute_kpis(filtered_df)

    st.title("Monitor Sísmico USGS — Dashboard Interactivo")

    if "last_refresh_msg" in st.session_state:
        st.success(st.session_state.pop("last_refresh_msg"))

    if not data.runs.empty:
        last = data.runs.iloc[0]
        st.caption(
            f"Última corrida: **Run #{int(last['run_id'])}** · "
            f"Estado: `{last['status']}` · Región: `{last['region'] or '-'}` · "
            f"Finalizada (UTC): `{last['finished_at_utc'] or '-'}` · "
            f"Total acumulado en SQLite: **{len(data.earthquakes)}** eventos"
        )
    else:
        st.caption(f"Base conectada: `{db_path}` · Sin corridas registradas todavía.")

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Eventos visibles", f"{kpis['total_events']}")
    c2.metric("Magnitud máxima", _fmt_metric(kpis["max_magnitude"]))
    c3.metric("Magnitud promedio", _fmt_metric(kpis["avg_magnitude"]))
    c4.metric("Prof. promedio", _fmt_metric(kpis["avg_depth_km"], " km"))
    c5.metric("Sismos M ≥ 5.0", f"{kpis['events_mag_5_plus']}")
    c6.metric("Alertas tsunami", f"{kpis['tsunami_flags']}")

    if kpis["strongest_place"]:
        st.info(
            f"**Evento más intenso en la vista actual:** M {kpis['max_magnitude']} "
            f"— {kpis['strongest_place']} (profundidad máx. en vista: "
            f"{_fmt_metric(kpis['deepest_km'], ' km')})"
        )

    st.subheader("Mapa interactivo de sismos y bordes de placas tectónicas")

    ctrl1, ctrl2, ctrl3, ctrl4 = st.columns([1.4, 1.1, 1.0, 0.9])
    basemap_key = ctrl1.selectbox(
        "Mapa base abierto",
        options=list(BASEMAP_LABELS),
        format_func=lambda key: BASEMAP_LABELS[key],
        index=0,
    )
    color_mode = ctrl2.radio(
        "Colorear puntos por",
        options=["magnitude", "depth"],
        format_func=lambda key: "Magnitud" if key == "magnitude" else "Profundidad",
        horizontal=True,
    )
    show_plates = ctrl3.checkbox("Mostrar bordes de placas", value=True)
    show_plate_labels = ctrl3.checkbox(
        "Etiquetas de placas",
        value=True,
        disabled=not show_plates,
    )
    pitch = ctrl4.slider("Inclinación (°)", min_value=0, max_value=60, value=0)

    plates_data = None
    if show_plates:
        all_plate_names = _cached_all_plate_names(str(TECTONIC_PLATES_PATH))
        selected_plates = st.multiselect(
            "Filtrar placas tectónicas (dejá vacío para mostrar todas)",
            options=all_plate_names,
            default=[],
            placeholder="Todas las placas tectónicas activas (ej. Placa de Nazca, Placa Sudamericana)...",
        )
        selected_tuple = tuple(selected_plates) if selected_plates else None
        plates_data = _cached_plates(str(TECTONIC_PLATES_PATH), selected_tuple)

    _render_point_legend(color_mode)

    points_df = prepare_map_points(filtered_df, color_by=color_mode)
    deck = build_seismic_map_deck(
        points_df,
        basemap=basemap_key,
        pitch=float(pitch),
        plates_data=plates_data,
        show_plate_labels=show_plate_labels,
    )
    st.pydeck_chart(deck, width="stretch", height=560)
    st.caption(
        "Pasá el cursor sobre cada punto resaltado para ver magnitud, profundidad "
        "y hora de Chile. Mantené clic derecho (o `Ctrl + arrastrar`) para inclinar "
        "o rotar el mapa. Placas tectónicas: dataset abierto PB2002 (Peter Bird)."
    )

    if show_plates and plates_data is not None:
        _render_plate_legend(plates_data.legend)

    st.subheader("Análisis interactivo")
    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        st.plotly_chart(build_daily_chart(filtered_df), width="stretch")
    with chart_col2:
        st.plotly_chart(build_category_chart(filtered_df), width="stretch")

    st.plotly_chart(build_depth_mag_chart(filtered_df), width="stretch")

    st.subheader("Explorador de eventos y auditoría del pipeline")
    tab_events, tab_runs = st.tabs(["Eventos sísmicos", "Historial de corridas"])

    with tab_events:
        if filtered_df.empty:
            st.warning("No hay eventos que coincidan con los filtros seleccionados.")
        else:
            display_cols = [
                "time_chile",
                "magnitude",
                "mag_category",
                "depth_km",
                "depth_category",
                "place",
                "sig",
                "tsunami",
                "url",
            ]
            st.dataframe(
                filtered_df[display_cols],
                width="stretch",
                hide_index=True,
                column_config={
                    "time_chile": st.column_config.TextColumn("Fecha (Chile)"),
                    "magnitude": st.column_config.NumberColumn("Mag.", format="%.2f"),
                    "mag_category": st.column_config.TextColumn("Cat. mag."),
                    "depth_km": st.column_config.NumberColumn(
                        "Prof. (km)", format="%.1f"
                    ),
                    "depth_category": st.column_config.TextColumn("Cat. prof."),
                    "place": st.column_config.TextColumn("Lugar"),
                    "sig": st.column_config.NumberColumn("Sig."),
                    "tsunami": st.column_config.NumberColumn("Tsunami"),
                    "url": st.column_config.LinkColumn(
                        "Ficha USGS", display_text="Ver"
                    ),
                },
            )
            csv_bytes = filtered_df.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="Descargar vista filtrada (CSV)",
                data=csv_bytes,
                file_name="sismos_filtrados.csv",
                mime="text/csv",
            )

    with tab_runs:
        if data.runs.empty:
            st.info("No existen corridas registradas en pipeline_runs.")
        else:
            st.dataframe(data.runs, width="stretch", hide_index=True)


if __name__ == "__main__":
    render_app()
