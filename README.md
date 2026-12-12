# usgs-sismos-etl

Pipeline ETL local e interactivo en Python que extrae eventos sísmicos reales desde la API pública GeoJSON de **USGS**, limpia y valida los registros, los almacena de forma incremental e idempotente en **SQLite**, exporta tablas analíticas en CSV listas para **Power BI**, genera boletines automáticos en **Markdown/HTML** con gráficos y ofrece un **dashboard web interactivo en Streamlit** con mapa sobre **OpenStreetMap** y bordes de **placas tectónicas**.

> **Stack principal:** Python 3 · Requests · Pandas · SQLite (`sqlite3`) · Matplotlib (`Agg`) · Streamlit · PyDeck (MapLibre / OpenStreetMap) · Plotly · Pytest · Ruff

---

## Características principales

- **Extracción trazable (`extract.py`):** consulta el servicio FDSN Event Web Service de USGS con rango de fechas en UTC, magnitud mínima y preajustes geográficos (`chile`, `sudamerica`, `global`), guardando cada descarga cruda en `data/raw/`.
- **Transformación y calidad de datos (`transform.py`):** aplana GeoJSON, convierte timestamps epoch (ms) a UTC y hora local de Chile (`America/Santiago`), categoriza magnitud y profundidad, deduplica por `event_id` conservando la actualización más reciente (`updated_utc`) y descarta registros inválidos con métricas de calidad.
- **Carga incremental sin duplicados (`load.py`):** administra `data/usgs_sismos.db` con `UPSERT` idempotente, auditoría de corridas en `pipeline_runs`, vistas analíticas SQL y exportación automática en `utf-8-sig` para Power BI.
- **Boletines estáticos automáticos (`report.py`):** genera 3 gráficos PNG en modo no interactivo (`Agg`) y reportes `reporte_sismos.md` y `reporte_sismos.html`.
- **Orquestación de punta a punta (`pipeline.py`):** encadena `extract -> transform -> load -> report` en un solo comando auditable.
- **Dashboard web interactivo (`dashboard.py` + `run_dashboard.py`):**
  - Botón **Actualizar USGS** para ejecutar el pipeline en vivo desde la interfaz y refrescar SQLite sin duplicados.
  - Mapa interactivo sobre estilos abiertos basados en **OpenStreetMap** (sin API keys) con **puntos resaltados por magnitud o profundidad**, **leyenda visual de colores** y **bordes de placas tectónicas diferenciados por nombre y color** (dataset abierto `PB2002`).
  - Filtros combinables (fechas, magnitud, categorías, búsqueda por localidad), KPIs dinámicos, gráficos interactivos Plotly, descarga CSV y tabla de auditoría.

---

## Arquitectura del proyecto

```mermaid
flowchart LR
    A["USGS GeoJSON API"] --> B["extract.py"]
    B --> C["data/raw/*.geojson"]
    C --> D["transform.py"]
    D --> E["data/processed/*_limpio.csv"]
    E --> F["load.py"]
    F --> G["data/usgs_sismos.db"]
    G --> H["data/exports/*.csv (Power BI)"]
    G --> I["report.py -> reports/"]
    G --> J["dashboard.py (Streamlit + OpenStreetMap + Placas)"]
```

| Módulo | Responsabilidad | Salida principal |
| --- | --- | --- |
| `src/usgs_etl/config.py` | Rutas del proyecto, URL de USGS, preajustes geográficos, reglas de categorías y ruta del dataset de placas. | Configuración compartida |
| `src/usgs_etl/extract.py` | Consulta HTTP a USGS, validación de parámetros y GeoJSON, guardado crudo trazable. | `data/raw/*.geojson` |
| `src/usgs_etl/transform.py` | Aplanado, zonas horarias UTC / Chile, categorización, deduplicación y métricas de calidad. | `data/processed/*_limpio.csv` |
| `src/usgs_etl/load.py` | Esquema SQLite, `UPSERT` idempotente, auditoría `pipeline_runs` y exportación BI. | `data/usgs_sismos.db` + `data/exports/*.csv` |
| `src/usgs_etl/report.py` | KPIs desde SQLite, 3 gráficos PNG (`Agg`) y boletines Markdown/HTML. | `reports/figures/*.png` + `reporte_sismos.md`/`.html` |
| `src/usgs_etl/pipeline.py` | Orquestador `extract -> transform -> load -> report` con manejo de fallos auditado. | Corrida completa E2E |
| `src/usgs_etl/dashboard_data.py` | Carga SQLite, filtros, KPIs, capas PyDeck (puntos + placas `PB2002`), leyendas y gráficos Plotly. | Objetos testeables offline |
| `src/usgs_etl/dashboard.py` | Interfaz web en Streamlit con refresco en vivo contra USGS. | App web local (`http://localhost:8501`) |
| `run_dashboard.py` | Lanzador Python para abrir el dashboard directamente en el navegador desde terminal o Spyder. | Servidor Streamlit + apertura automática |

---

## Estructura de carpetas

```text
usgs-sismos-etl/
├── AGENTS.md
├── README.md
├── pytest.ini
├── requirements.txt
├── run_dashboard.py
├── data/
│   ├── raw/                          # Descargas GeoJSON crudas (no versionadas)
│   ├── processed/                    # Datasets limpios por lote (no versionados)
│   ├── exports/                      # CSVs finales listos para Power BI
│   └── usgs_sismos.db                # Base SQLite local persistente
├── docs/
│   ├── ARCHITECTURE.md               # Diseño técnico, contratos y esquema SQL
│   ├── DECISIONS.md                  # Registro de decisiones técnicas (ADR)
│   └── BITACORA.md                   # Registro cronológico de hitos y pruebas
├── reports/
│   ├── figures/                      # Gráficos PNG generados por matplotlib
│   ├── reporte_sismos.md             # Boletín automático en Markdown
│   └── reporte_sismos.html           # Boletín automático en HTML
├── src/
│   └── usgs_etl/
│       ├── __init__.py
│       ├── assets/
│       │   └── tectonic_plates.geojson
│       ├── config.py
│       ├── extract.py
│       ├── transform.py
│       ├── load.py
│       ├── report.py
│       ├── pipeline.py
│       ├── dashboard_data.py
│       └── dashboard.py
└── tests/
    ├── conftest.py
    ├── test_extract.py
    ├── test_transform.py
    ├── test_load.py
    ├── test_report.py
    ├── test_pipeline.py
    └── test_dashboard.py
```

---

## Instalación

### Windows (PowerShell)

```powershell
git clone https://github.com/maxneira2003-alt/usgs-sismos-etl.git
cd usgs-sismos-etl

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

*(Opcional para importar `usgs_etl` sin definir `PYTHONPATH` en cada sesión: crear `.venv\Lib\site-packages\usgs_etl.pth` con la ruta absoluta a la carpeta `src`.)*

### Linux / macOS

```bash
git clone https://github.com/maxneira2003-alt/usgs-sismos-etl.git
cd usgs-sismos-etl

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### Configuración en Spyder

1. Abre **Herramientas > Preferencias > Intérprete de Python** (*Tools > Preferences > Python interpreter*).
2. Selecciona **Usar el siguiente intérprete de Python** y elige:
   - Windows: `.venv\Scripts\python.exe`
   - Linux/macOS: `.venv/bin/python`
3. Agrega la carpeta `src` del repositorio en **Herramientas > Administrador de PYTHONPATH** (si no configuraste el archivo `.pth`).
4. Abre una nueva consola IPython.

---

## Uso

### 1. Abrir el dashboard web interactivo (Streamlit)

Desde terminal:

```powershell
python run_dashboard.py
```

O en **Spyder**: abre `run_dashboard.py` y presiona **F5**. El lanzador utiliza automáticamente `.venv`, arranca Streamlit en segundo plano sin bloqueos de onboarding y abre `http://localhost:8501` en tu navegador.

Opciones útiles del lanzador:
- `python run_dashboard.py --port 8502` — cambia el puerto local.
- `python run_dashboard.py --no-browser` — inicia el servidor sin abrir pestaña automáticamente.
- `python run_dashboard.py --db-path ruta/otra.db` — apunta a una base SQLite alternativa.

### 2. Ejecutar el pipeline completo por CLI

En Windows PowerShell (con `.venv` activo):

```powershell
$env:PYTHONPATH = "src"
python -m usgs_etl.pipeline --days 7 --region chile --min-mag 2.5
```

En Linux/macOS:

```bash
PYTHONPATH=src python -m usgs_etl.pipeline --days 7 --region chile --min-mag 2.5
```

Argumentos principales:
- `--days`: ventana en días hacia atrás si no se especifica `--start-date` (por defecto `7`).
- `--start-date` / `--end-date`: fechas ISO-8601 (si no incluyen zona horaria se interpretan en UTC).
- `--region`: `chile` (por defecto en `pipeline.py`), `sudamerica` o `global`.
- `--min-mag`: magnitud mínima opcional (`-1.0` a `10.0`).
- `--db-path`: ruta personalizada de SQLite.

### 3. Ejecutar módulos por separado

```powershell
python -m usgs_etl.extract --region chile --min-magnitude 4.5 -v
python -m usgs_etl.transform
python -m usgs_etl.load
python -m usgs_etl.report
```

---

## Esquema SQLite (`data/usgs_sismos.db`)

- **Tabla `earthquakes`**:
  - Clave primaria: `event_id`.
  - Columnas: `time_utc`, `time_chile`, `updated_utc`, `magnitude`, `mag_type`, `place`, `status`, `tsunami`, `sig`, `url`, `longitude`, `latitude`, `depth_km`, `mag_category`, `depth_category`, `loaded_at_utc`.
  - Índices: `idx_earthquakes_time_utc`, `idx_earthquakes_magnitude`, `idx_earthquakes_mag_category`.
  - Idempotencia: `INSERT ... ON CONFLICT(event_id) DO UPDATE` solo actualiza cuando llega un `updated_utc` más reciente que el registrado.
- **Tabla `pipeline_runs`**:
  - Registra cada ejecución (`run_id`, `started_at_utc`, `finished_at_utc`, `region`, `start_date`, `end_date`, `min_magnitude`, `raw_file`, `raw_count`, `valid_count`, `duplicate_count`, `discarded_count`, `loaded_count`, `status`, `error_message`).
- **Vistas SQL analíticas**:
  - `vw_daily_summary`: conteo diario, magnitud promedio/máxima y profundidad promedio en hora de Chile.
  - `vw_mag_category_summary`: conteo, magnitud promedio y porcentaje por categoría de magnitud.
  - `vw_top_events`: sismos ordenados por magnitud y significancia (`sig`).

---

## Salidas analíticas y reportes

- **`data/exports/` (CSV `utf-8-sig` listos para Power BI / Excel):**
  - `earthquakes_clean.csv`
  - `daily_summary.csv`
  - `mag_category_summary.csv`
- **`reports/`:**
  - `reporte_sismos.md` y `reporte_sismos.html`
  - `figures/sismos_diarios.png`, `figures/categorias_magnitud.png`, `figures/profundidad_vs_magnitud.png`

### Exploración rápida desde Spyder

```python
import sqlite3
import pandas as pd

db_path = "data/usgs_sismos.db"
with sqlite3.connect(db_path) as conn:
    df_sismos = pd.read_sql_query(
        "SELECT * FROM earthquakes ORDER BY time_utc DESC LIMIT 20", conn
    )
    df_runs = pd.read_sql_query(
        "SELECT * FROM pipeline_runs ORDER BY run_id DESC", conn
    )
    df_diario = pd.read_sql_query("SELECT * FROM vw_daily_summary", conn)

df_bi = pd.read_csv("data/exports/earthquakes_clean.csv")
```

---

## Calidad de código y pruebas

Las pruebas unitarias son **100 % offline**: `tests/conftest.py` bloquea cualquier tráfico HTTP real y cada prueba opera sobre `tmp_path` y bases SQLite temporales.

```powershell
ruff check .
ruff format --check .
pytest -v
```

---

## Fuentes de datos y atribución

- **Datos sísmicos:** [USGS Earthquake Hazards Program API](https://earthquake.usgs.gov/fdsnws/event/1/query) (dominio público, sin clave API).
- **Mapas base abiertos:** [OpenStreetMap](https://www.openstreetmap.org/copyright), [CARTO Basemaps](https://carto.com/basemaps) y [OpenFreeMap](https://openfreemap.org/).
- **Bordes de placas tectónicas:** modelo global **PB2002** (Peter Bird, 2003; colección GeoJSON mantenida por Hugo Ahlenius en `fraxen/tectonicplates`).
