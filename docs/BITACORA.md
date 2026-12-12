# Bitácora del proyecto (`BITACORA.md`)

## 2026-12-11 – Hito 1: Extracción desde la API de USGS

### Objetivo
Construir la capa `extract` para consultar eventos sísmicos GeoJSON de USGS, guardar la respuesta cruda de forma trazable en `data/raw/`, manejar errores de red/HTTP/JSON y exponer una CLI ejecutable desde terminal y Spyder.

### Lo implementado
- Actualización de `AGENTS.md` para flujo local con agente único (Antigravity), sin Git, bajo supervisión del usuario.
- Documentación inicial en `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` y `docs/BITACORA.md`.
- Configuración base en `src/usgs_etl/config.py` (URL de USGS, constantes por defecto, `RAW_DATA_DIR` y preajustes `global`, `chile`, `sudamerica`).
- Módulo de extracción en `src/usgs_etl/extract.py` con normalización UTC, validación de parámetros previa a la red, manejo de excepciones (`ApiRequestError`, `InvalidGeoJSONError`), logging informativo, guardado en `data/raw/` y CLI (`python -m usgs_etl.extract`).
- Pruebas unitarias 100% offline en `tests/conftest.py` y `tests/test_extract.py`.

---

## 2026-12-11 – Hito 2: Transformación y calidad de datos

### Objetivo
Aplanar los archivos GeoJSON crudos, normalizar fechas a UTC y `America/Santiago`, categorizar magnitud y profundidad, deduplicar por `event_id` y descartar registros inválidos midiendo métricas de calidad.

### Lo implementado
- Ampliación de `src/usgs_etl/config.py` con rutas del pipeline, zona horaria `America/Santiago`, reglas de categorización (`MAG_CATEGORIES`, `DEPTH_CATEGORIES`, `MAG_CATEGORY_ORDER`) y columnas canónicas `EVENT_COLUMNS`.
- Módulo `src/usgs_etl/transform.py` con `find_latest_raw_file`, `load_raw_geojson`, `flatten_features`, `clean_events`, `QualityMetrics`, `save_processed_csv`, `run_transform` y CLI (`python -m usgs_etl.transform`).
- Pruebas offline en `tests/test_transform.py` cubriendo conversión UTC/Chile, bordes de categorías, deduplicación por `updated_utc`, descarte de registros inválidos y archivo vacío.

---

## 2026-12-11 – Hito 3: Carga incremental en SQLite y exportables Power BI

### Objetivo
Persistir los eventos limpios en SQLite sin duplicados, auditar corridas en `pipeline_runs`, crear vistas analíticas y exportar CSVs listos para Power BI.

### Lo implementado
- Módulo `src/usgs_etl/load.py` con `connect`, `init_db` (tablas `earthquakes` y `pipeline_runs`, 3 índices y vistas `vw_daily_summary`, `vw_mag_category_summary`, `vw_top_events`), `upsert_earthquakes` (idempotente y condicionado a `updated_utc`), `start_run`, `finish_run`, `export_tables` (`utf-8-sig` en `data/exports/`) y CLI (`python -m usgs_etl.load`).
- Pruebas offline en `tests/test_load.py` sobre bases temporales verificando esquema, idempotencia, actualización condicional, vistas y los 3 CSVs exportados.

---

## 2026-12-11 – Hito 4: Generación de gráficos y boletines

### Objetivo
Generar automáticamente 3 gráficos PNG y boletines en Markdown y HTML con KPIs, top 10 eventos y métricas de calidad.

### Lo implementado
- Módulo `src/usgs_etl/report.py` usando Matplotlib orientado a objetos (`Figure` + `FigureCanvasAgg`) sin ventanas interactivas para generar `sismos_diarios.png`, `categorias_magnitud.png` y `profundidad_vs_magnitud.png` en `reports/figures/`, además de `reports/reporte_sismos.md` y `reports/reporte_sismos.html`.
- Soporte robusto para base vacía (0 eventos sin fallos).
- Pruebas offline en `tests/test_report.py` y CLI (`python -m usgs_etl.report`).

---

## 2026-12-11 – Hito 5: Orquestador E2E y documentación consolidada

### Objetivo
Encadenar las 4 capas en un único comando auditable, consolidar la documentación en español y validar de extremo a extremo contra la API real de USGS.

### Lo implementado
- Módulo `src/usgs_etl/pipeline.py` con `run_pipeline`, registro de estados `running`/`success`/`failed` en `pipeline_runs` y CLI (`python -m usgs_etl.pipeline`).
- Pruebas integrales offline en `tests/test_pipeline.py` verificando el flujo completo, segunda corrida idempotente y registro de fallos ante timeout.
- Guía completa en `README.md` y actualización final de `AGENTS.md`, `docs/ARCHITECTURE.md` y `docs/DECISIONS.md`.

---

## Validación final

- `ruff check .`: aprobado (`All checks passed!`).
- `ruff format --check .`: aprobado.
- `pytest -v`: **44 pruebas aprobadas** (`44 passed`, 100% offline con mocks y `tmp_path`).
- **Corridas reales contra USGS (`python -m usgs_etl.pipeline --days 7 --region chile --min-mag 2.5`):**
  - **1.ª corrida:** `13` eventos extraídos, `13` válidos, `13` eventos en `earthquakes` (`run_id=1`, `status=success`, `1` fila en `pipeline_runs`).
  - **2.ª corrida:** `13` eventos extraídos, `13` válidos, **`13` eventos en `earthquakes`** (sin duplicados, `run_id=2`, `2` filas en `pipeline_runs`).
- **Salidas verificadas:** `data/exports/earthquakes_clean.csv`, `data/exports/daily_summary.csv`, `data/exports/mag_category_summary.csv`, `reports/figures/*.png` (3 PNGs), `reports/reporte_sismos.md` y `reports/reporte_sismos.html`.

---

## 2026-12-12 – Hito 6: Dashboard web interactivo (Streamlit + OpenStreetMap + Placas)

### Objetivo
Construir una interfaz web interactiva conectada a SQLite y al orquestador `run_pipeline` con actualización en vivo desde USGS, mapa abierto sobre OpenStreetMap con puntos resaltados, leyenda explícita de colores, bordes de placas tectónicas diferenciados por nombre y lanzador Python directo para navegador/Spyder.

### Lo implementado
- Instalación de `streamlit` (incluye `pydeck`) y `plotly` en `.venv`, actualización de `requirements.txt` y configuración de `.venv/Lib/site-packages/usgs_etl.pth`.
- Dataset local abierto `src/usgs_etl/assets/tectonic_plates.geojson` (`PB2002`, 52 placas y microplacas globales).
- `src/usgs_etl/dashboard_data.py`: carga desde SQLite, filtros combinados, KPIs dinámicos, puntos resaltados (halo + núcleo) coloreables por magnitud o profundidad, leyendas de color sincronizadas, capas de placas tectónicas (`GeoJsonLayer` + `TextLayer` con nombres en español y tildes) y 3 gráficos interactivos Plotly.
- `src/usgs_etl/dashboard.py`: app Streamlit con barra lateral de actualización en vivo contra USGS (`run_pipeline`), recarga local, filtros, KPIs, mapa interactivo con selector/leyenda de placas, análisis interactivo, tabla con enlace a USGS y descarga CSV, e historial de `pipeline_runs`.
- `run_dashboard.py`: lanzador Python en modo headless que usa `.venv`, evita el bloqueo de onboarding de Streamlit, detecta instancias ya activas y abre `http://localhost:8501` automáticamente.
- `tests/test_dashboard.py`: pruebas unitarias offline sobre carga, filtros, KPIs, leyendas, placas tectónicas, mapa sin columnas, gráficos Plotly y lanzador.
- Consolidación final de `README.md` y documentación en `docs/`.

### Validación final
- `ruff check .` y `ruff format --check .`: aprobados sin errores.
- `pytest -v`: **54 pruebas aprobadas** (`54 passed`, 100% offline).
- Verificación visual en vivo en navegador: leyenda de colores, puntos resaltados, bordes y etiquetas con tildes de placas tectónicas, gráficos Plotly y tabla verificados con cero errores en consola.
