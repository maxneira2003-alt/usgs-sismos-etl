# AGENTS.md

## 1. Contexto del proyecto
Pipeline ETL local en Python que consume datos sísmicos desde la API pública de USGS, limpia y valida los eventos, los almacena en SQLite evitando duplicados, exporta tablas analíticas en CSV (listas para Power BI) y genera un reporte automático en Markdown/HTML.

## 2. Convenciones de idioma y estilo
- Documentación, bitácora, reportes, commits y Pull Requests en **español** (se permiten términos técnicos estándar en inglés).
- Código Python, nombres de archivos y columnas SQL sin tildes ni `ñ`, manteniendo un criterio consistente dentro de cada módulo.
- Formato y linting obligatorios con `ruff`.

## 3. Entorno y dependencias
- Python 3 en entorno virtual local (`.venv`).
- Base de datos local: SQLite (librería estándar `sqlite3`).
- Dependencias declaradas en `requirements.txt`. No introducir servicios pagos ni credenciales externas.

## 4. Roles de agentes
- **Antigravity (Planificación y Revisión):**
  - Diseña la arquitectura de cada hito y define criterios de aceptación claros antes de codificar.
  - Revisa diffs y Pull Requests buscando errores de lógica, calidad de datos, deuda técnica o desvíos del alcance.
  - Propone actualizaciones en `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` y `docs/BITACORA.md` cuando corresponda.
- **Codex (Implementación):**
  - Implementa un único hito acotado por rama siguiendo el plan aprobado.
  - Escribe código modular dentro de `src/usgs_etl/` y pruebas unitarias en `tests/`.
  - Antes de finalizar una tarea, debe validar localmente con `ruff check .` y `pytest`.

## 5. Flujo de Git y definición de terminado
- Después del Hito 0, queda prohibido hacer commits directos en `main`.
- Crear una rama por tarea: `feat/<hito>`, `fix/<error>`, `docs/<tema>`.
- Mensajes de commit claros en español con prefijo convencional (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
- No subir datos crudos (`data/raw/`), bases `.db` ni archivos temporales.
- Un hito está terminado solo cuando pasan `ruff check .` y `pytest`, y el Pull Request fue revisado.
