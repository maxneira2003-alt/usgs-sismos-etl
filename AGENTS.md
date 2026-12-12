# AGENTS.md

## 1. Contexto del proyecto
Pipeline ETL local en Python que consume datos sísmicos desde la API pública de USGS, limpia y valida los eventos, los almacena en SQLite evitando duplicados, exporta tablas analíticas en CSV (listas para Power BI), genera un reporte automático en Markdown/HTML y ofrece un dashboard web interactivo en Streamlit con mapa sobre OpenStreetMap y placas tectónicas.

## 2. Convenciones de idioma y estilo
- Documentación, bitácora, reportes, commits y Pull Requests en **español** (se permiten términos técnicos estándar en inglés).
- Código Python, nombres de archivos y columnas SQL sin tildes ni `ñ`, manteniendo un criterio consistente dentro de cada módulo.
- Formato y linting obligatorios con `ruff`.

## 3. Entorno y dependencias
- Python 3 en entorno virtual local (`.venv`).
- Base de datos local: SQLite (librería estándar `sqlite3`).
- Dependencias declaradas en `requirements.txt`. No introducir servicios pagos ni credenciales externas.

## 4. Rol del agente
- **Antigravity (Agente único, bajo supervisión del usuario):**
  - **Planificación:** diseña la arquitectura de cada hito y define criterios de aceptación claros antes de codificar.
  - **Documentación:** mantiene actualizados `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` y `docs/BITACORA.md`.
  - **Implementación:** desarrolla cada hito acotado en su rama correspondiente con código modular en `src/usgs_etl/`.
  - **Pruebas:** implementa pruebas unitarias en `tests/` (100% offline con mocks) y valida localmente con `ruff check .` y `pytest` antes de subir cambios.
  - **Autorevisión técnica:** revisa sus propios cambios buscando errores de lógica, calidad de datos, deuda técnica o desvíos del alcance.
  - **Gestión de GitHub:** gestiona ramas, commits, `git push`, creación y merge de Pull Requests hacia `main` respetando la protección de rama, bajo autorización del usuario.

## 5. Flujo de Git y definición de terminado
- La rama `main` está protegida en GitHub (`Proteger main`); todos los cambios se integran mediante rama de trabajo + Pull Request.
- Crear una rama por tarea: `feat/<tema>`, `fix/<error>`, `docs/<tema>`.
- Mensajes de commit claros en español con prefijo convencional (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
- No subir datos crudos (`data/raw/`), procesados (`data/processed/`), exportables (`data/exports/`), gráficos/reportes generados (`reports/`) ni bases `.db`.
- Un hito está terminado cuando pasan `ruff check .`, `ruff format --check .` y `pytest`, la documentación está alineada y el Pull Request fue integrado en `main`.
