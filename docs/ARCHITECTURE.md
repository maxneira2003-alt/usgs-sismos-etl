# Arquitectura del proyecto (`usgs-sismos-etl`)

## 1. Visión general por capas

El pipeline ETL procesa eventos sísmicos desde la API pública de USGS hasta SQLite, exportables CSV para Power BI y reportes automáticos:

| Capa / Módulo | Entrada | Responsabilidad principal | Salida |
| --- | --- | --- | --- |
| **1. Extracción** (`extract.py`) | API USGS (GeoJSON) | Consulta por rango UTC, magnitud mínima y preajuste geográfico con manejo de red/timeout/HTTP. | `data/raw/*.geojson` |
| **2. Transformación** (`transform.py`) | GeoJSON en `data/raw/` | Aplana features, convierte epoch ms a UTC y `America/Santiago`, valida, categoriza y deduplica. | `data/processed/*_limpio.csv` |
| **3. Carga y exportación** (`load.py`) | CSV limpio / DataFrame | Inicializa esquema SQLite, ejecuta `UPSERT` idempotente, registra `pipeline_runs` y exporta CSVs. | `data/usgs_sismos.db` + `data/exports/*.csv` |
| **4. Reporte** (`report.py`) | Tablas y vistas SQLite | Calcula KPIs, genera 3 gráficos PNG (`Agg`) y emite boletines Markdown y HTML. | `reports/figures/*.png` + `reporte_sismos.md`/`.html` |
| **5. Orquestador** (`pipeline.py`) | Argumentos CLI / función Python | Ejecuta `extract -> transform -> load -> report` auditando estados en `pipeline_runs`. | Corrida completa end-to-end |
| **6. Dashboard interactivo** (`dashboard_data.py`, `dashboard.py`, `run_dashboard.py`) | SQLite + `run_pipeline` + `tectonic_plates.geojson` | Vista web interactiva en Streamlit con refresco directo contra USGS, mapa sobre OpenStreetMap con puntos resaltados, leyenda de colores y bordes de placas tectónicas (`PB2002`). | App web en `http://localhost:8501` |

```mermaid
flowchart LR
    A["USGS GeoJSON API"] --> B["extract.py"]
    B --> C["data/raw/*.geojson"]
    C --> D["transform.py"]
    D --> E["data/processed/*_limpio.csv"]
    E --> F["load.py"]
    F --> G["data/usgs_sismos.db"]
    G --> H["data/exports/*.csv"]
    G --> I["report.py"]
    I --> J["reports/figures/*.png + reporte_sismos.md/.html"]
```

## 2. Estructura de archivos

```text
usgs-sismos-etl/
├── AGENTS.md
├── README.md
├── pytest.ini
├── requirements.txt
├── data/
│   ├── raw/                  # GeoJSON crudos trazables
│   ├── processed/            # CSVs limpios por lote
│   ├── exports/              # CSVs analíticos para Power BI
│   └── usgs_sismos.db        # Base SQLite local persistente
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DECISIONS.md
│   └── BITACORA.md
├── reports/
│   ├── figures/              # Gráficos PNG generados con matplotlib (Agg)
│   ├── reporte_sismos.md
│   └── reporte_sismos.html
├── src/usgs_etl/
│   ├── __init__.py
│   ├── assets/
│   │   └── tectonic_plates.geojson  # Polígonos PB2002 de 52 placas tectónicas
│   ├── config.py             # Rutas, constantes, preajustes y reglas de categorización
│   ├── extract.py            # Extracción HTTP + validación GeoJSON
│   ├── transform.py          # Aplanado, limpieza, zonas horarias y deduplicación
│   ├── load.py               # Esquema SQLite, UPSERT, auditoría y exports
│   ├── report.py             # KPIs, gráficos Agg y reportes MD/HTML
│   ├── pipeline.py           # Orquestador E2E
│   ├── dashboard_data.py     # Datos, filtros, mapa PyDeck (puntos + placas) y Plotly
│   └── dashboard.py          # App interactiva en Streamlit
├── run_dashboard.py          # Lanzador Python para abrir el dashboard en el navegador
└── tests/
    ├── conftest.py
    ├── test_extract.py
    ├── test_transform.py
    ├── test_load.py
    ├── test_report.py
    ├── test_pipeline.py
    └── test_dashboard.py
```

## 3. Contratos por capa

### 3.1. Extracción (`extract.py`)
- **Preajustes de región (`REGION_PRESETS`):** `global` (sin filtro), `chile` (`lat -56..-17, lon -80..-66`), `sudamerica` (`lat -56..13, lon -82..-34`). Por defecto `extract.py` usa `global` y `pipeline.py` usa `chile`.
- **Nombre de salida en `data/raw/`:** `usgs_<region>_<inicio>_<fin>_ext<extraccion>.geojson` con timestamps UTC `YYYYMMDDTHHMMSSZ` (sin `:`).
- **Validación previa a red:** `start < end`, `days > 0`, región válida, `min_magnitude` en `[-1.0, 10.0]` y `timeout > 0`.

### 3.2. Transformación (`transform.py`)
- **Columnas de salida (`EVENT_COLUMNS`):** `event_id`, `time_utc`, `time_chile`, `updated_utc`, `magnitude`, `mag_type`, `place`, `status`, `tsunami`, `sig`, `url`, `longitude`, `latitude`, `depth_km`, `mag_category`, `depth_category`.
- **Formato de fechas:** texto `%Y-%m-%d %H:%M:%S` (`time_utc` y `updated_utc` en UTC; `time_chile` en `America/Santiago` vía `zoneinfo` + `tzdata`).
- **Reglas de calidad:**
  - Se descartan filas con `event_id` nulo/vacío, `time_utc` inválido, `latitude` fuera de `[-90, 90]` o `longitude` fuera de `[-180, 180]`.
  - Se deduplica por `event_id` conservando el registro con `updated_utc` más reciente.
  - Se emiten métricas `QualityMetrics(read_count, valid_count, duplicate_count, discarded_count)` cumpliendo `read_count = valid_count + duplicate_count + discarded_count`.
- **Categorización:**
  - `mag_category`: `>=7.0 mayor`, `>=6.0 fuerte`, `>=5.0 moderado`, `>=4.0 ligero`, `>=2.0 menor`, `<2.0 micro`, nulo/NaN `sin_dato`.
  - `depth_category`: `>=300.0 profundo`, `>=70.0 intermedio`, `<70.0 superficial`, nulo/NaN `sin_dato`.
- **Archivo generado:** `data/processed/<stem_raw>_limpio.csv` en UTF-8.

### 3.3. Carga y exportación (`load.py`)
- **Tabla `earthquakes`:** PK `event_id`, todas las columnas de `EVENT_COLUMNS` más `loaded_at_utc`. Índices en `time_utc`, `magnitude` y `mag_category`.
- **Idempotencia (`UPSERT`):** `ON CONFLICT(event_id) DO UPDATE` solo actualiza si `excluded.updated_utc` es mayor que el almacenado (o si el almacenado era nulo).
- **Tabla `pipeline_runs`:** registra `run_id`, parámetros de entrada, métricas de calidad, `raw_file`, `status` (`running`, `success`, `failed`) y `error_message`.
- **Vistas SQL (recreadas en `init_db`):**
  - `vw_daily_summary`: agregación diaria en fecha local de Chile (`event_date_chile`, `event_count`, `avg_magnitude`, `max_magnitude`, `avg_depth_km`).
  - `vw_mag_category_summary`: conteo, magnitud promedio y porcentaje por categoría ordenado según `MAG_CATEGORY_ORDER`.
  - `vw_top_events`: eventos con magnitud no nula ordenados por `magnitude DESC, sig DESC, time_utc DESC`.
- **Exports Power BI (`data/exports/`):** `earthquakes_clean.csv`, `daily_summary.csv` y `mag_category_summary.csv` en `utf-8-sig`.

### 3.4. Reporte (`report.py`)
- **Gráficos PNG (`reports/figures/`, backend `Agg` sin `pyplot`):**
  - `sismos_diarios.png`: barras de conteo diario y línea de magnitud máxima.
  - `categorias_magnitud.png`: barras de conteo por `mag_category`.
  - `profundidad_vs_magnitud.png`: dispersión con eje vertical invertido.
  - Ante 0 eventos genera figuras informativas con *"Sin datos disponibles"*.
- **Boletines (`reports/`):** `reporte_sismos.md` y `reporte_sismos.html` (CSS embebido y HTML escapado) con KPIs, top 10 eventos, métricas de la última corrida en `pipeline_runs` y enlaces relativos a `figures/`.

## 4. Manejo de errores y ejecución

- **Excepciones controladas:** `ValueError` (parámetros o JSON inválido), `ApiRequestError` (timeout, red, HTTP != 200), `InvalidGeoJSONError`, `FileNotFoundError`, `sqlite3.Error`. En CLIs devuelven código de salida `1`.
- **Auditoría ante fallos:** si el orquestador falla tras iniciar `pipeline_runs`, cierra el registro con `status = 'failed'` y el detalle en `error_message`.
- **Ejecución:** `$env:PYTHONPATH = "src"; python -m usgs_etl.pipeline --days 7 --region chile --min-mag 2.5`.
