"""Configuracion, rutas y reglas base del pipeline ETL de sismos USGS."""

from dataclasses import dataclass
from pathlib import Path

USGS_API_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
DEFAULT_DAYS = 7
DEFAULT_TIMEOUT = 30  # segundos

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
EXPORTS_DIR = DATA_DIR / "exports"
DB_PATH = DATA_DIR / "usgs_sismos.db"
REPORTS_DIR = PROJECT_ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
TECTONIC_PLATES_PATH = (
    Path(__file__).resolve().parent / "assets" / "tectonic_plates.geojson"
)

CHILE_TZ = "America/Santiago"
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"


@dataclass(frozen=True)
class BoundingBox:
    """Limites geograficos rectangulares en grados decimales."""

    min_latitude: float
    max_latitude: float
    min_longitude: float
    max_longitude: float


REGION_PRESETS: dict[str, BoundingBox | None] = {
    "global": None,
    "chile": BoundingBox(-56.0, -17.0, -80.0, -66.0),
    "sudamerica": BoundingBox(-56.0, 13.0, -82.0, -34.0),
}
DEFAULT_REGION = "global"
PIPELINE_DEFAULT_REGION = "chile"

# Categorias de magnitud: (limite_inferior_inclusivo, nombre), evaluadas de mayor a menor
MAG_CATEGORIES: list[tuple[float, str]] = [
    (7.0, "mayor"),
    (6.0, "fuerte"),
    (5.0, "moderado"),
    (4.0, "ligero"),
    (2.0, "menor"),
    (float("-inf"), "micro"),
]
MAG_CATEGORY_ORDER: list[str] = [
    "micro",
    "menor",
    "ligero",
    "moderado",
    "fuerte",
    "mayor",
    "sin_dato",
]

# Profundidad (km): <70 superficial, 70-<300 intermedio, >=300 profundo
DEPTH_CATEGORIES: list[tuple[float, str]] = [
    (300.0, "profundo"),
    (70.0, "intermedio"),
    (float("-inf"), "superficial"),
]
MISSING_CATEGORY = "sin_dato"

EVENT_COLUMNS: list[str] = [
    "event_id",
    "time_utc",
    "time_chile",
    "updated_utc",
    "magnitude",
    "mag_type",
    "place",
    "status",
    "tsunami",
    "sig",
    "url",
    "longitude",
    "latitude",
    "depth_km",
    "mag_category",
    "depth_category",
]
