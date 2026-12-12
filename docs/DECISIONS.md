# Decisiones técnicas (`DECISIONS.md`)

## D-001: SQLite de librería estándar como base local
- **Fecha:** 2026-12-11
- **Decisión:** Utilizar `sqlite3` (incluido en Python) para el almacenamiento estructurado en `data/usgs_sismos.db`.
- **Motivo:** Evitar servidores externos, credenciales o dependencias innecesarias manteniendo portabilidad local.
- **Consecuencias:** Base autocontenida en un único archivo y fácil de consultar desde Python, Spyder o herramientas SQL.

## D-002: Persistencia del GeoJSON crudo sin transformaciones
- **Fecha:** 2026-12-11
- **Decisión:** Guardar en `data/raw/` la respuesta GeoJSON original devuelta por USGS antes de cualquier limpieza.
- **Motivo:** Garantizar trazabilidad, auditoría y capacidad de reprocesar datos localmente sin volver a consultar la API.
- **Consecuencias:** Se consume espacio local (datos locales, no forman parte del código) y la limpieza queda desacoplada en `transform.py`.

## D-003: Estandarización de fechas y horas en UTC en extracción
- **Fecha:** 2026-12-11
- **Decisión:** Normalizar todas las fechas a UTC (sin microsegundos) al consultar USGS y nombrar archivos; los `datetime` *naive* se interpretan como UTC y los *aware* se convierten a UTC.
- **Motivo:** Evitar ambigüedades por cambios de horario local y mantener consistencia con la API de USGS.
- **Consecuencias:** La CLI documenta que las fechas sin sufijo horario se asumen en UTC.

## D-004: Pruebas unitarias 100% offline mediante mocks
- **Fecha:** 2026-12-11
- **Decisión:** Bloquear tráfico HTTP real en `tests/conftest.py` y simular respuestas de `requests.get`, usando `tmp_path` y bases SQLite temporales.
- **Motivo:** Asegurar pruebas deterministas, rápidas y reproducibles sin depender de internet ni disponibilidad de USGS.
- **Consecuencias:** La verificación contra el endpoint real se realiza de forma controlada en corridas manuales del pipeline.

## D-005: Flujo con agente único (Antigravity) y publicación por Pull Request en GitHub
- **Fecha:** 2026-12-12
- **Decisión:** Consolidar en Antigravity la planificación, documentación, implementación, pruebas y gestión de GitHub (ramas, commits, push y Pull Requests hacia `main` protegida).
- **Motivo:** Simplificar la coordinación en un único agente manteniendo disciplina de ramas y protección de `main`.
- **Consecuencias:** Todos los cambios se integran a `main` mediante Pull Request tras validar `ruff` y `pytest`.

## D-006: Sin nuevas dependencias externas fuera de `requirements.txt`
- **Fecha:** 2026-12-11
- **Decisión:** Utilizar únicamente los paquetes base (`requests`, `pandas`, `matplotlib`, `pytest`, `ruff`) y la librería estándar (`sqlite3`, `zoneinfo`, `argparse`, `json`, `html`, `dataclasses`, `pathlib`).
- **Motivo:** Mantener el entorno liviano, reproducible y sin dependencias extra como `tabulate` o `jinja2`.
- **Consecuencias:** El formateo de tablas Markdown en `report.py` se implementa con un helper propio simple.

## D-007: Rutas resueltas desde la raíz del proyecto
- **Fecha:** 2026-12-11
- **Decisión:** Calcular las rutas por defecto a partir de `PROJECT_ROOT` (`Path(__file__).resolve().parents[2]`) en lugar de depender del directorio de trabajo actual (`cwd`).
- **Motivo:** Garantizar que el pipeline funcione igual desde la terminal en Windows PowerShell o desde Spyder con otro directorio activo.
- **Consecuencias:** Cualquier destino alternativo se pasa explícitamente mediante parámetros o argumentos CLI.

## D-008: Fechas como texto ISO (`%Y-%m-%d %H:%M:%S`) con columnas separadas UTC y Chile
- **Fecha:** 2026-12-11
- **Decisión:** Almacenar `time_utc`, `time_chile` (zona `America/Santiago` vía `zoneinfo` + `tzdata`) y `updated_utc` como texto uniforme `YYYY-MM-DD HH:MM:SS`.
- **Motivo:** Facilitar ordenamiento lexicográfico, comparaciones `>` en SQLite, compatibilidad directa con `date(time_chile)` y lectura limpia en Power BI/Excel.
- **Consecuencias:** Requiere mantener `tzdata` instalado en Windows (ya incluido como dependencia de `pandas`).

## D-009: Umbrales explícitos y centralizados para categorías de magnitud y profundidad
- **Fecha:** 2026-12-11
- **Decisión:** Definir `MAG_CATEGORIES`, `MAG_CATEGORY_ORDER` y `DEPTH_CATEGORIES` en `config.py`, asignando `sin_dato` a valores nulos o no finitos.
- **Motivo:** Evitar reglas dispersas entre transformación, vistas SQL y gráficos del reporte.
- **Consecuencias:** Cualquier ajuste futuro de rangos se realiza en un solo punto.

## D-010: Carga idempotente mediante `UPSERT` condicionado a `updated_utc`
- **Fecha:** 2026-12-11
- **Decisión:** Usar `INSERT ... ON CONFLICT(event_id) DO UPDATE` solo cuando `excluded.updated_utc` es mayor que el registro existente (o este último es nulo).
- **Motivo:** Permitir re-ejecuciones frecuentes sin duplicar sismos ni sobreescribir revisiones más recientes de USGS con datos antiguos.
- **Consecuencias:** La tabla `earthquakes` se mantiene consistente ante lotes solapados.

## D-011: Exportación de CSVs analíticos con codificación `utf-8-sig`
- **Fecha:** 2026-12-11
- **Decisión:** Guardar los archivos de `data/exports/` con BOM UTF-8 (`encoding="utf-8-sig"`).
- **Motivo:** Asegurar que Power BI Desktop y Excel en Windows reconozcan tildes y caracteres especiales en `place` automáticamente.
- **Consecuencias:** Los CSVs intermedios en `data/processed/` se mantienen en `utf-8` estándar y los de consumo BI en `utf-8-sig`.

## D-012: Generación de gráficos con API orientada a objetos de Matplotlib (`Agg`)
- **Fecha:** 2026-12-11
- **Decisión:** Usar `matplotlib.figure.Figure` + `FigureCanvasAgg` en lugar de `matplotlib.pyplot`.
- **Motivo:** Evitar ventanas emergentes, estado global compartido entre ejecuciones en Spyder y errores de orden de importación al usar `ruff`.
- **Consecuencias:** Generación de PNGs limpia y segura tanto en CLI como en sesiones interactivas.

## D-013: Región por defecto `chile` en el orquestador y `global` en extracción directa
- **Fecha:** 2026-12-11
- **Decisión:** Mantener `DEFAULT_REGION = "global"` en `extract.py` y usar `PIPELINE_DEFAULT_REGION = "chile"` en `pipeline.py`.
- **Motivo:** Respetar la API original del Hito 1 sin romper sus pruebas y ofrecer un valor por defecto acotado al ejecutar el pipeline completo.
- **Consecuencias:** El usuario puede cambiar de región en ambos puntos con `--region`.

## D-014: Recreación idempotente de vistas SQL en `init_db`
- **Fecha:** 2026-12-11
- **Decisión:** Ejecutar `DROP VIEW IF EXISTS` seguido de `CREATE VIEW` en cada llamada a `init_db`.
- **Motivo:** Garantizar que cambios en las consultas analíticas (`vw_daily_summary`, `vw_mag_category_summary`, `vw_top_events`) se apliquen sobre bases ya existentes sin migraciones manuales.
- **Consecuencias:** Operación rápida y sin impacto en los datos almacenados en las tablas.

## D-015: Auditoría completa de corridas en `pipeline_runs`
- **Fecha:** 2026-12-11
- **Decisión:** Registrar el inicio (`running`) antes de extraer y actualizar el cierre a `success` (con métricas) o `failed` (con `error_message`) en `pipeline_runs`.
- **Motivo:** Dar trazabilidad operativa y reflejar la calidad de datos de la última ejecución en los reportes.
- **Consecuencias:** Cada ejecución del pipeline queda auditada incluso cuando ocurren fallos de red o validación.

## D-016: Dashboard web interactivo en Streamlit con mapa abierto y placas tectónicas
- **Fecha:** 2026-12-12
- **Decisión:** Agregar `streamlit` (con `pydeck`) y `plotly` a `requirements.txt` junto con el dataset local abierto `src/usgs_etl/assets/tectonic_plates.geojson` (`PB2002`), separando la lógica testeable (`dashboard_data.py`), la interfaz (`dashboard.py`) y el lanzador directo (`run_dashboard.py`).
- **Motivo:** Permitir refrescar datos contra USGS con un clic, mostrar los sismos como puntos resaltados con leyenda explícita de colores sobre estilos abiertos basados en OpenStreetMap (CARTO Voyager, CARTO Dark y OpenFreeMap Liberty, sin API keys) y visualizar los bordes de placas tectónicas diferenciados por nombre sin depender de internet para las geometrías de placas.
- **Consecuencias:** `run_dashboard.py` inicia Streamlit en modo `--server.headless true` (evitando bloqueos de onboarding), abre automáticamente el navegador y detecta si ya hay una instancia activa; `.venv/Lib/site-packages/usgs_etl.pth` permite importar `usgs_etl` desde Spyder y PowerShell sin configurar `PYTHONPATH`.
