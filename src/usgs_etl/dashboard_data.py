"""Preparacion de datos, KPIs, mapa interactivo con placas y graficos para Streamlit."""

import json
import math
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
from plotly.subplots import make_subplots

from usgs_etl.config import (
    DB_PATH,
    MAG_CATEGORY_ORDER,
    MISSING_CATEGORY,
    TECTONIC_PLATES_PATH,
)
from usgs_etl.load import connect, init_db

DEFAULT_MAP_CENTER: tuple[float, float] = (-33.45, -70.66)
DEFAULT_MAP_ZOOM: float = 4.2

# Estilos MapLibre GL abiertos basados en datos de OpenStreetMap (sin API key)
DEFAULT_BASEMAP = "osm_voyager"

BASEMAP_STYLES: dict[str, str] = {
    "osm_voyager": "https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json",
    "osm_dark": "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
    "osm_liberty": "https://tiles.openfreemap.org/styles/liberty",
}

BASEMAP_LABELS: dict[str, str] = {
    "osm_voyager": "OpenStreetMap Claro (CARTO Voyager)",
    "osm_dark": "OpenStreetMap Oscuro (CARTO Dark)",
    "osm_liberty": "OpenStreetMap Vectorial (OpenFreeMap Liberty)",
}

# Leyendas de colores (sincronizadas 1 a 1 con las funciones de color)
MAGNITUDE_LEGEND: list[dict[str, Any]] = [
    {"label": "Micro", "range": "< 2.0", "rgba": (65, 130, 215, 245), "hex": "#4182D7"},
    {
        "label": "Menor",
        "range": "2.0 – 3.9",
        "rgba": (40, 175, 165, 245),
        "hex": "#28AFA5",
    },
    {
        "label": "Ligero",
        "range": "4.0 – 4.9",
        "rgba": (245, 185, 35, 245),
        "hex": "#F5B923",
    },
    {
        "label": "Moderado",
        "range": "5.0 – 5.9",
        "rgba": (245, 115, 25, 245),
        "hex": "#F57319",
    },
    {
        "label": "Fuerte",
        "range": "6.0 – 6.9",
        "rgba": (225, 45, 35, 245),
        "hex": "#E12D23",
    },
    {
        "label": "Mayor",
        "range": ">= 7.0",
        "rgba": (180, 15, 35, 245),
        "hex": "#B40F23",
    },
    {
        "label": "Sin dato",
        "range": "N/D",
        "rgba": (140, 145, 155, 235),
        "hex": "#8C919B",
    },
]

DEPTH_LEGEND: list[dict[str, Any]] = [
    {
        "label": "Superficial",
        "range": "< 70 km",
        "rgba": (235, 65, 45, 245),
        "hex": "#EB412D",
    },
    {
        "label": "Intermedio",
        "range": "70 – 299 km",
        "rgba": (245, 175, 30, 245),
        "hex": "#F5AF1E",
    },
    {
        "label": "Profundo",
        "range": ">= 300 km",
        "rgba": (35, 145, 235, 245),
        "hex": "#2391EB",
    },
    {
        "label": "Sin dato",
        "range": "N/D",
        "rgba": (140, 145, 155, 235),
        "hex": "#8C919B",
    },
]

# Nombres en espanol para las principales placas tectonicas del dataset PB2002
PLATE_NAMES_ES: dict[str, str] = {
    "NZ": "Placa de Nazca",
    "SA": "Placa Sudamericana",
    "AN": "Placa Antártica",
    "SC": "Placa de Scotia",
    "AP": "Microplaca del Altiplano",
    "ND": "Microplaca Andes del Norte",
    "JZ": "Microplaca Juan Fernández",
    "EA": "Microplaca de Pascua",
    "SL": "Microplaca Shetland",
    "SW": "Microplaca Sandwich",
    "CO": "Placa de Cocos",
    "CA": "Placa del Caribe",
    "PA": "Placa del Pacífico",
    "NA": "Placa Norteamericana",
    "AF": "Placa Africana",
    "EU": "Placa Euroasiática",
    "AU": "Placa Australiana",
    "IN": "Placa India",
    "AR": "Placa Arábiga",
    "PS": "Placa del Mar de Filipinas",
    "JF": "Placa Juan de Fuca",
    "SO": "Placa Somalí",
    "SU": "Placa de la Sonda",
    "AM": "Placa de Amur",
    "OK": "Placa de Ojotsk",
    "AT": "Placa de Anatolia",
    "PM": "Microplaca de Panamá",
    "RI": "Microplaca de Rivera",
    "GP": "Microplaca de Galápagos",
}

# Colores diferenciados para las placas principales (RGB)
_FEATURED_PLATE_COLORS: dict[str, tuple[int, int, int]] = {
    "NZ": (0, 168, 232),
    "SA": (16, 185, 129),
    "AN": (139, 92, 246),
    "SC": (236, 72, 153),
    "AP": (217, 119, 6),
    "ND": (132, 204, 22),
    "JZ": (20, 184, 166),
    "EA": (99, 102, 241),
    "SL": (244, 63, 94),
    "SW": (168, 85, 247),
    "CO": (34, 197, 94),
    "CA": (249, 115, 22),
    "PA": (37, 99, 235),
    "NA": (220, 38, 38),
    "AF": (202, 138, 4),
    "EU": (79, 70, 229),
    "AU": (219, 39, 119),
    "IN": (14, 165, 233),
    "AR": (234, 88, 12),
    "PS": (147, 51, 234),
    "JF": (5, 150, 105),
}

_FALLBACK_PLATE_PALETTE: list[tuple[int, int, int]] = [
    (59, 130, 246),
    (16, 185, 129),
    (245, 158, 11),
    (239, 68, 68),
    (168, 85, 247),
    (236, 72, 153),
    (6, 182, 212),
    (132, 204, 22),
    (249, 115, 22),
    (99, 102, 241),
]

# Posiciones curadas de etiquetas (lon, lat) para placas grandes y de la region
_CURATED_PLATE_ANCHORS: dict[str, tuple[float, float]] = {
    "NZ": (-86.0, -24.0),
    "SA": (-52.0, -18.0),
    "AN": (-74.0, -64.5),
    "SC": (-52.0, -57.5),
    "AP": (-68.2, -19.5),
    "ND": (-75.5, 2.5),
    "JZ": (-109.5, -33.5),
    "EA": (-113.0, -25.0),
    "CO": (-94.0, 9.0),
    "CA": (-74.0, 15.0),
    "PA": (-140.0, 0.0),
    "NA": (-100.0, 40.0),
    "AF": (20.0, 5.0),
    "EU": (50.0, 52.0),
    "AU": (134.0, -25.0),
    "IN": (78.0, 20.0),
    "AR": (45.0, 24.0),
    "PS": (134.0, 18.0),
    "JF": (-127.0, 45.0),
}

_PRIORITY_PLATES: list[str] = [
    "Placa de Nazca",
    "Placa Sudamericana",
    "Placa Antártica",
    "Placa de Scotia",
    "Microplaca del Altiplano",
    "Microplaca Andes del Norte",
    "Microplaca Juan Fernández",
    "Placa del Pacífico",
    "Placa de Cocos",
    "Placa del Caribe",
]

# Placas principales que se etiquetan por defecto cuando estan todas visibles
_MAJOR_PLATE_CODES: set[str] = {
    "NZ",
    "SA",
    "AN",
    "SC",
    "CO",
    "CA",
    "PA",
    "NA",
    "AF",
    "EU",
    "AU",
    "IN",
    "AR",
    "PS",
    "JF",
}


@dataclass(frozen=True)
class DashboardData:
    """Tablas cargadas desde SQLite para el dashboard interactivo."""

    earthquakes: pd.DataFrame
    runs: pd.DataFrame


@dataclass(frozen=True)
class TectonicPlatesData:
    """Bordes de placas tectonicas enriquecidos con nombres, etiquetas y colores."""

    geojson: dict[str, Any]
    labels_df: pd.DataFrame
    legend: list[dict[str, str]]
    all_plate_names: list[str]


def get_color_legend(color_by: str = "magnitude") -> list[dict[str, Any]]:
    """Retorna la leyenda de colores correspondiente al modo activo."""
    if color_by == "depth":
        return list(DEPTH_LEGEND)
    return list(MAGNITUDE_LEGEND)


def _plate_display_name(code: str, raw_name: str) -> str:
    """Retorna el nombre en espanol de una placa tectonica."""
    if code in PLATE_NAMES_ES:
        return PLATE_NAMES_ES[code]
    return f"Placa {raw_name}"


def _plate_rgb(code: str) -> tuple[int, int, int]:
    """Asigna un color RGB estable y distinguible a cada codigo de placa."""
    if code in _FEATURED_PLATE_COLORS:
        return _FEATURED_PLATE_COLORS[code]
    idx = sum(ord(ch) for ch in code) % len(_FALLBACK_PLATE_PALETTE)
    return _FALLBACK_PLATE_PALETTE[idx]


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _geometry_anchor(geometry: dict[str, Any]) -> tuple[float, float] | None:
    """Estima un punto interior aproximado (lon, lat) para etiquetar una placa."""
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates")
    if not coords:
        return None

    rings: list[list[list[float]]] = []
    if geom_type == "Polygon":
        rings.append(coords[0])
    elif geom_type == "MultiPolygon":
        for poly in coords:
            if poly:
                rings.append(poly[0])
    else:
        return None

    if not rings:
        return None

    largest_ring = max(rings, key=len)
    lons = [pt[0] for pt in largest_ring if len(pt) >= 2]
    lats = [pt[1] for pt in largest_ring if len(pt) >= 2]
    if not lons or not lats:
        return None
    return (sum(lons) / len(lons), sum(lats) / len(lats))


def load_tectonic_plates(
    plates_path: str | Path = TECTONIC_PLATES_PATH,
    selected_plates: list[str] | None = None,
) -> TectonicPlatesData:
    """Carga el GeoJSON local de placas tectonicas separado por nombre de placa."""
    path = Path(plates_path)
    if not path.is_file():
        empty_labels = pd.DataFrame(
            columns=["plate_name", "code", "longitude", "latitude", "color"]
        )
        return TectonicPlatesData(
            geojson={"type": "FeatureCollection", "features": []},
            labels_df=empty_labels,
            legend=[],
            all_plate_names=[],
        )

    raw_data = json.loads(path.read_text(encoding="utf-8"))
    raw_features = raw_data.get("features", [])

    selected_set = set(selected_plates) if selected_plates is not None else None
    all_names_set: set[str] = set()
    enriched_features: list[dict[str, Any]] = []
    plate_meta: dict[str, dict[str, Any]] = {}

    for feature in raw_features:
        props = feature.get("properties") or {}
        code = str(props.get("Code") or "UNK").strip()
        raw_name = str(props.get("PlateName") or code).strip()
        display_name = _plate_display_name(code, raw_name)
        all_names_set.add(display_name)

        if selected_set is not None and display_name not in selected_set:
            continue

        rgb = _plate_rgb(code)
        enriched_props = {
            **props,
            "plate_name_es": display_name,
            "line_color": [rgb[0], rgb[1], rgb[2], 230],
            "fill_color": [rgb[0], rgb[1], rgb[2], 18],
        }
        enriched_features.append(
            {
                "type": "Feature",
                "properties": enriched_props,
                "geometry": feature.get("geometry"),
            }
        )

        if display_name not in plate_meta:
            anchor = _CURATED_PLATE_ANCHORS.get(code)
            if anchor is None and isinstance(feature.get("geometry"), dict):
                anchor = _geometry_anchor(feature["geometry"])
            plate_meta[display_name] = {
                "code": code,
                "name": display_name,
                "hex": _rgb_to_hex(rgb),
                "rgb": rgb,
                "anchor": anchor,
            }

    priority_index = {name: idx for idx, name in enumerate(_PRIORITY_PLATES)}

    def _sort_key(name: str) -> tuple[int, str]:
        return (priority_index.get(name, len(_PRIORITY_PLATES)), name)

    all_plate_names = sorted(all_names_set, key=_sort_key)
    ordered_active_names = sorted(plate_meta, key=_sort_key)

    label_rows: list[dict[str, Any]] = []
    legend: list[dict[str, str]] = []
    for name in ordered_active_names:
        meta = plate_meta[name]
        legend.append(
            {
                "code": meta["code"],
                "name": meta["name"],
                "hex": meta["hex"],
            }
        )
        include_label = selected_set is not None or meta["code"] in _MAJOR_PLATE_CODES
        anchor = meta["anchor"]
        if include_label and anchor is not None:
            rgb = meta["rgb"]
            label_rows.append(
                {
                    "plate_name": name,
                    "code": meta["code"],
                    "longitude": anchor[0],
                    "latitude": anchor[1],
                    "color": [rgb[0], rgb[1], rgb[2], 255],
                }
            )

    labels_df = pd.DataFrame(
        label_rows,
        columns=["plate_name", "code", "longitude", "latitude", "color"],
    )
    return TectonicPlatesData(
        geojson={"type": "FeatureCollection", "features": enriched_features},
        labels_df=labels_df,
        legend=legend,
        all_plate_names=all_plate_names,
    )


def load_dashboard_frames(db_path: str | Path = DB_PATH) -> DashboardData:
    """Lee earthquakes y pipeline_runs desde SQLite cerrando la conexion."""
    with closing(connect(db_path)) as conn:
        init_db(conn)
        earthquakes = pd.read_sql_query(
            "SELECT * FROM earthquakes ORDER BY time_utc DESC",
            conn,
        )
        runs = pd.read_sql_query(
            "SELECT * FROM pipeline_runs ORDER BY run_id DESC",
            conn,
        )

    if earthquakes.empty:
        earthquakes["event_date_chile"] = pd.Series(dtype="object")
    else:
        earthquakes["event_date_chile"] = (
            earthquakes["time_chile"].fillna("").astype(str).str.slice(0, 10)
        )

    return DashboardData(earthquakes=earthquakes, runs=runs)


def _date_to_iso(value: date | str) -> str:
    """Convierte date o str a formato ISO YYYY-MM-DD."""
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10]


def filter_earthquakes(
    df: pd.DataFrame,
    *,
    date_start: date | str | None = None,
    date_end: date | str | None = None,
    min_mag: float | None = None,
    max_mag: float | None = None,
    mag_categories: list[str] | None = None,
    depth_categories: list[str] | None = None,
    search_place: str | None = None,
) -> pd.DataFrame:
    """Aplica filtros combinados sobre el DataFrame de sismos."""
    if df.empty:
        return df.copy()

    working = df.copy()
    if "event_date_chile" not in working.columns:
        working["event_date_chile"] = (
            working["time_chile"].fillna("").astype(str).str.slice(0, 10)
        )

    mask = pd.Series(True, index=working.index)

    if date_start is not None:
        mask &= working["event_date_chile"] >= _date_to_iso(date_start)
    if date_end is not None:
        mask &= working["event_date_chile"] <= _date_to_iso(date_end)
    if min_mag is not None:
        mask &= working["magnitude"].ge(min_mag)
    if max_mag is not None:
        mask &= working["magnitude"].le(max_mag)
    if mag_categories is not None:
        mask &= working["mag_category"].isin(mag_categories)
    if depth_categories is not None:
        mask &= working["depth_category"].isin(depth_categories)
    if search_place is not None and search_place.strip():
        query = search_place.strip()
        mask &= (
            working["place"]
            .fillna("")
            .astype(str)
            .str.contains(query, case=False, regex=False)
        )

    return working.loc[mask].reset_index(drop=True)


def compute_kpis(df: pd.DataFrame) -> dict[str, Any]:
    """Calcula KPIs dinamicos sobre los eventos filtrados."""
    if df.empty:
        return {
            "total_events": 0,
            "max_magnitude": None,
            "avg_magnitude": None,
            "avg_depth_km": None,
            "events_mag_5_plus": 0,
            "tsunami_flags": 0,
            "deepest_km": None,
            "strongest_place": None,
        }

    mag_series = pd.to_numeric(df["magnitude"], errors="coerce")
    depth_series = pd.to_numeric(df["depth_km"], errors="coerce")
    tsunami_series = pd.to_numeric(df["tsunami"], errors="coerce")

    valid_mag = mag_series.dropna()
    valid_depth = depth_series.dropna()

    max_mag = round(float(valid_mag.max()), 2) if not valid_mag.empty else None
    avg_mag = round(float(valid_mag.mean()), 2) if not valid_mag.empty else None
    avg_depth = round(float(valid_depth.mean()), 1) if not valid_depth.empty else None
    deepest = round(float(valid_depth.max()), 1) if not valid_depth.empty else None

    strongest_place = None
    if not valid_mag.empty:
        idx_max = valid_mag.idxmax()
        raw_place = df.loc[idx_max, "place"]
        if raw_place is not None and not pd.isna(raw_place):
            strongest_place = str(raw_place)

    return {
        "total_events": len(df),
        "max_magnitude": max_mag,
        "avg_magnitude": avg_mag,
        "avg_depth_km": avg_depth,
        "events_mag_5_plus": int((valid_mag >= 5.0).sum()),
        "tsunami_flags": int((tsunami_series == 1).sum()),
        "deepest_km": deepest,
        "strongest_place": strongest_place,
    }


def _color_by_magnitude(value: object) -> tuple[int, int, int, int]:
    """Asigna color RGBA segun severidad de magnitud."""
    if value is None or pd.isna(value):
        return (140, 145, 155, 235)
    mag = float(value)
    if not math.isfinite(mag):
        return (140, 145, 155, 235)
    if mag >= 7.0:
        return (180, 15, 35, 245)
    if mag >= 6.0:
        return (225, 45, 35, 245)
    if mag >= 5.0:
        return (245, 115, 25, 245)
    if mag >= 4.0:
        return (245, 185, 35, 245)
    if mag >= 2.0:
        return (40, 175, 165, 245)
    return (65, 130, 215, 245)


def _color_by_depth(category: object) -> tuple[int, int, int, int]:
    """Asigna color RGBA segun profundidad focal."""
    if category == "superficial":
        return (235, 65, 45, 245)
    if category == "intermedio":
        return (245, 175, 30, 245)
    if category == "profundo":
        return (35, 145, 235, 245)
    return (140, 145, 155, 235)


def _safe_float(value: object, default: float) -> float:
    if value is None or pd.isna(value):
        return default
    numeric = float(value)
    return numeric if math.isfinite(numeric) else default


def _fmt_optional(value: object, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "Sin dato"
    if isinstance(value, float):
        return f"{value:.1f}{suffix}"
    return f"{value}{suffix}"


def prepare_map_points(
    df: pd.DataFrame,
    *,
    color_by: str = "magnitude",
) -> pd.DataFrame:
    """Enriquece los sismos con radios resaltados, colores y etiquetas tooltip."""
    if df.empty:
        return pd.DataFrame(
            columns=[
                "event_id",
                "latitude",
                "longitude",
                "core_radius_m",
                "halo_radius_m",
                "color_r",
                "color_g",
                "color_b",
                "color_a",
                "mag_label",
                "depth_label",
                "place_label",
                "time_chile_label",
                "mag_category_label",
                "depth_category_label",
                "sig_label",
            ]
        )

    valid = df.dropna(subset=["latitude", "longitude"]).copy()
    if valid.empty:
        return prepare_map_points(pd.DataFrame(), color_by=color_by)

    valid["latitude"] = pd.to_numeric(valid["latitude"], errors="coerce")
    valid["longitude"] = pd.to_numeric(valid["longitude"], errors="coerce")
    valid = valid.dropna(subset=["latitude", "longitude"]).reset_index(drop=True)

    core_radii: list[float] = []
    halo_radii: list[float] = []
    colors: list[tuple[int, int, int, int]] = []

    for row in valid.itertuples(index=False):
        mag_val = max(_safe_float(row.magnitude, 1.0), 0.8)
        core = round((mag_val**1.8) * 1400.0, 1)
        core_radii.append(core)
        halo_radii.append(round(core * 2.1, 1))
        if color_by == "depth":
            colors.append(_color_by_depth(row.depth_category))
        else:
            colors.append(_color_by_magnitude(row.magnitude))

    valid["core_radius_m"] = core_radii
    valid["halo_radius_m"] = halo_radii
    valid["color_r"] = [c[0] for c in colors]
    valid["color_g"] = [c[1] for c in colors]
    valid["color_b"] = [c[2] for c in colors]
    valid["color_a"] = [c[3] for c in colors]
    valid["mag_label"] = valid["magnitude"].map(lambda v: _fmt_optional(v))
    valid["depth_label"] = valid["depth_km"].map(lambda v: _fmt_optional(v, " km"))
    valid["place_label"] = valid["place"].map(
        lambda v: str(v) if v is not None and not pd.isna(v) else "Ubicación sin dato"
    )
    valid["time_chile_label"] = valid["time_chile"].map(
        lambda v: str(v) if v is not None and not pd.isna(v) else "Sin dato"
    )
    valid["mag_category_label"] = valid["mag_category"].fillna(MISSING_CATEGORY)
    valid["depth_category_label"] = valid["depth_category"].fillna(MISSING_CATEGORY)
    valid["sig_label"] = valid["sig"].map(
        lambda v: str(int(v)) if v is not None and not pd.isna(v) else "Sin dato"
    )
    return valid


def compute_view_state(
    points_df: pd.DataFrame,
    *,
    pitch: float = 0.0,
    bearing: float = 0.0,
) -> pdk.ViewState:
    """Calcula el encuadre inicial del mapa segun la dispersion espacial."""
    if points_df.empty:
        return pdk.ViewState(
            latitude=DEFAULT_MAP_CENTER[0],
            longitude=DEFAULT_MAP_CENTER[1],
            zoom=DEFAULT_MAP_ZOOM,
            pitch=pitch,
            bearing=bearing,
        )

    lat_min = float(points_df["latitude"].min())
    lat_max = float(points_df["latitude"].max())
    lon_min = float(points_df["longitude"].min())
    lon_max = float(points_df["longitude"].max())

    center_lat = (lat_min + lat_max) / 2.0
    center_lon = (lon_min + lon_max) / 2.0
    span = max(lat_max - lat_min, lon_max - lon_min)

    if span > 100:
        zoom = 1.6
    elif span > 45:
        zoom = 2.8
    elif span > 20:
        zoom = 3.8
    elif span > 10:
        zoom = 4.5
    elif span > 4:
        zoom = 5.4
    else:
        zoom = 6.2

    return pdk.ViewState(
        latitude=center_lat,
        longitude=center_lon,
        zoom=zoom,
        pitch=pitch,
        bearing=bearing,
    )


def build_seismic_map_deck(
    points_df: pd.DataFrame,
    *,
    basemap: str = DEFAULT_BASEMAP,
    pitch: float = 0.0,
    bearing: float = 0.0,
    plates_data: TectonicPlatesData | None = None,
    show_plate_labels: bool = True,
) -> pdk.Deck:
    """Construye el mapa interactivo con bordes de placas y puntos resaltados."""
    map_style = BASEMAP_STYLES.get(basemap, BASEMAP_STYLES[DEFAULT_BASEMAP])
    view_state = compute_view_state(points_df, pitch=pitch, bearing=bearing)

    layers: list[pdk.Layer] = []

    if plates_data is not None and plates_data.geojson.get("features"):
        plates_layer = pdk.Layer(
            "GeoJsonLayer",
            id="tectonic-plates",
            data=plates_data.geojson,
            stroked=True,
            filled=True,
            get_line_color="properties.line_color",
            get_fill_color="properties.fill_color",
            line_width_min_pixels=2,
            pickable=False,
        )
        layers.append(plates_layer)

        if show_plate_labels and not plates_data.labels_df.empty:
            labels_layer = pdk.Layer(
                "TextLayer",
                id="tectonic-plate-labels",
                data=plates_data.labels_df,
                get_position="[longitude, latitude]",
                get_text="plate_name",
                get_color=[248, 250, 252, 255],
                get_size=12,
                size_units="'pixels'",
                size_min_pixels=10,
                size_max_pixels=13,
                character_set="'auto'",
                font_family="'Segoe UI, Arial, sans-serif'",
                get_alignment_baseline="'center'",
                get_text_anchor="'middle'",
                background=True,
                get_background_color=[15, 23, 42, 215],
                background_padding=[5, 2, 5, 2],
                pickable=False,
            )
            layers.append(labels_layer)

    if not points_df.empty:
        halo_layer = pdk.Layer(
            "ScatterplotLayer",
            id="earthquake-halo",
            data=points_df,
            get_position="[longitude, latitude]",
            get_radius="halo_radius_m",
            get_fill_color="[color_r, color_g, color_b, 85]",
            stroked=False,
            filled=True,
            radius_min_pixels=10,
            radius_max_pixels=36,
            pickable=False,
        )
        core_layer = pdk.Layer(
            "ScatterplotLayer",
            id="earthquake-points",
            data=points_df,
            get_position="[longitude, latitude]",
            get_radius="core_radius_m",
            get_fill_color="[color_r, color_g, color_b, color_a]",
            get_line_color=[255, 255, 255, 235],
            stroked=True,
            filled=True,
            line_width_min_pixels=1.5,
            radius_min_pixels=6,
            radius_max_pixels=20,
            pickable=True,
            auto_highlight=True,
        )
        layers.extend([halo_layer, core_layer])

    tooltip = {
        "html": (
            "<div style='font-family:Segoe UI,sans-serif;font-size:13px;line-height:1.4'>"
            "<strong>{place_label}</strong><br/>"
            "<b>Magnitud:</b> {mag_label} ({mag_category_label})<br/>"
            "<b>Profundidad:</b> {depth_label} ({depth_category_label})<br/>"
            "<b>Fecha Chile:</b> {time_chile_label}<br/>"
            "<b>Significancia (sig):</b> {sig_label}"
            "</div>"
        ),
        "style": {
            "backgroundColor": "rgba(15, 23, 42, 0.94)",
            "color": "#f8fafc",
            "borderRadius": "6px",
            "padding": "8px 10px",
        },
    }

    return pdk.Deck(
        layers=layers,
        initial_view_state=view_state,
        map_provider="carto",
        map_style=map_style,
        tooltip=tooltip,
    )


def _empty_plotly_figure(title: str) -> go.Figure:
    """Retorna una figura Plotly limpia cuando no hay datos para los filtros."""
    fig = go.Figure()
    fig.add_annotation(
        text="Sin datos disponibles para los filtros seleccionados",
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font={"size": 14, "color": "#64748b"},
    )
    fig.update_layout(
        title=title,
        xaxis={"visible": False},
        yaxis={"visible": False},
        height=380,
        margin={"l": 20, "r": 20, "t": 50, "b": 20},
    )
    return fig


def build_daily_chart(df: pd.DataFrame) -> go.Figure:
    """Grafico interactivo de conteo diario y magnitud maxima."""
    title = "Evolución diaria de sismos y magnitud máxima"
    if df.empty:
        return _empty_plotly_figure(title)

    working = df.copy()
    if "event_date_chile" not in working.columns:
        working["event_date_chile"] = (
            working["time_chile"].fillna("").astype(str).str.slice(0, 10)
        )

    daily = (
        working.groupby("event_date_chile", as_index=False)
        .agg(
            event_count=("event_id", "count"),
            max_magnitude=("magnitude", "max"),
        )
        .sort_values("event_date_chile")
    )

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=daily["event_date_chile"],
            y=daily["event_count"],
            name="Cantidad de sismos",
            marker_color="#2563eb",
            opacity=0.82,
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=daily["event_date_chile"],
            y=daily["max_magnitude"],
            name="Magnitud máxima",
            mode="lines+markers",
            line={"color": "#dc2626", "width": 2.5},
            marker={"size": 7},
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title=title,
        height=380,
        hovermode="x unified",
        legend={"orientation": "h", "y": 1.12},
        margin={"l": 20, "r": 20, "t": 60, "b": 30},
    )
    fig.update_xaxes(title_text="Fecha (hora Chile)")
    fig.update_yaxes(title_text="Cantidad de sismos", secondary_y=False)
    fig.update_yaxes(title_text="Magnitud máxima", secondary_y=True)
    return fig


def build_category_chart(df: pd.DataFrame) -> go.Figure:
    """Grafico interactivo de distribucion por categoria de magnitud."""
    title = "Distribución por categoría de magnitud"
    if df.empty:
        return _empty_plotly_figure(title)

    counts = (
        df["mag_category"]
        .fillna(MISSING_CATEGORY)
        .value_counts()
        .reindex(MAG_CATEGORY_ORDER, fill_value=0)
    )
    counts = counts[counts > 0]
    if counts.empty:
        return _empty_plotly_figure(title)

    fig = go.Figure(
        data=[
            go.Bar(
                x=counts.index.tolist(),
                y=counts.values.tolist(),
                marker_color="#0d9488",
                text=counts.values.tolist(),
                textposition="outside",
            )
        ]
    )
    fig.update_layout(
        title=title,
        xaxis_title="Categoría de magnitud",
        yaxis_title="Cantidad de eventos",
        height=380,
        margin={"l": 20, "r": 20, "t": 50, "b": 30},
    )
    return fig


def build_depth_mag_chart(df: pd.DataFrame) -> go.Figure:
    """Grafico de dispersion interactivo profundidad vs magnitud."""
    title = "Profundidad focal vs magnitud"
    valid = df.dropna(subset=["depth_km", "magnitude"]).copy()
    if valid.empty:
        return _empty_plotly_figure(title)

    hover_text = [
        (
            f"<b>{row.place or 'Sin lugar'}</b><br>"
            f"Magnitud: {_fmt_optional(row.magnitude)} ({row.mag_category})<br>"
            f"Profundidad: {_fmt_optional(row.depth_km, ' km')} ({row.depth_category})<br>"
            f"Fecha Chile: {row.time_chile}"
        )
        for row in valid.itertuples(index=False)
    ]

    fig = go.Figure(
        data=[
            go.Scatter(
                x=valid["magnitude"],
                y=valid["depth_km"],
                mode="markers",
                text=hover_text,
                hoverinfo="text",
                marker={
                    "size": (valid["magnitude"].clip(lower=1.0) * 3.0).tolist(),
                    "color": valid["magnitude"],
                    "colorscale": "YlOrRd",
                    "showscale": True,
                    "colorbar": {"title": "Mag."},
                    "opacity": 0.85,
                    "line": {"width": 0.8, "color": "#1e293b"},
                },
            )
        ]
    )
    fig.update_layout(
        title=title,
        xaxis_title="Magnitud",
        yaxis_title="Profundidad (km)",
        yaxis={"autorange": "reversed"},
        height=380,
        margin={"l": 20, "r": 20, "t": 50, "b": 30},
    )
    return fig
