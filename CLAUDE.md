# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Qué es

Local Prospect Radar: busca negocios locales en Google Maps (Playwright, sin sesión), detecta cuáles no tienen web
propia, los puntúa y los sigue en un tablero de prospectos. También analiza las reseñas negativas de un rubro
(Apify + Groq). Backend Python (FastAPI + CLI Typer + SQLite), frontend React/Vite/TypeScript (solo PC, modo
oscuro). `app.py` es la interfaz Streamlit vieja: sigue andando pero lo nuevo va en `frontend/`.

Todo el proyecto está en español rioplatense: textos de la interfaz, comentarios, docstrings, nombres de tests,
mensajes de error y de commit. Mantenerlo así.

## Comandos

Windows; el entorno es `.venv` (Python 3.11+) y Node 20+.

```powershell
pip install -r requirements-dev.txt; playwright install chromium      # una vez
cd frontend; npm install                                              # una vez

.venv\Scripts\python.exe -m pytest                                    # tests del backend (no abren el navegador)
.venv\Scripts\python.exe -m pytest tests/test_stages.py::test_the_entry_column_cannot_be_deleted -q
.venv\Scripts\python.exe -m gmaps_scraper.api [--port 8000] [--db data/leads.db] [--host 0.0.0.0]

cd frontend
npm test                                    # vitest (jsdom)
npx vitest run src/prospects/stages.test.tsx -t "panel de columnas"
npm run typecheck                           # tsc -b
npm run build                               # deja frontend/dist, que la API sirve en :8000
npm run dev                                 # :5173 con recarga; /api pasa a :8000 (la API tiene que estar corriendo)

.venv\Scripts\python.exe -m gmaps_scraper.main scrape -c "ferreterias" --coord "-31.41, -64.18" --radius-km 2 --show-browser -v
.venv\Scripts\python.exe -m gmaps_scraper.main import-url "<link de Maps>" [--list-id 2]
```

No hay linter configurado. `tests/test_api_deep.py::test_a_stopped_analysis_can_be_resumed_from_where_it_was`
depende de tiempos y a veces falla sola: volver a correrla antes de buscar un error.

## Arquitectura

**El buscador de Maps corre siempre como subproceso**, nunca dentro del servidor. La API (`api/runner.py`) lanza
`gmaps_scraper.main scrape` con la línea que arma un `CommandBuilder` (`proc.py`). El progreso sale de dos lugares:
el log del proceso, que `progress.py` traduce a fase, contadores y actividad, y la tabla `run_results`, de donde se
emite cada negocio completo. Todo eso llega al frontend por SSE (`/api/searches/{id}/events`). Para detener, se crea
un archivo de parada (`--stop-file`) y, si no alcanza, `kill_tree`. Lo mismo pasa con "agregar prospecto por link"
(`api/import_runner.py`), que lee la última línea `RESULTADO {json}`. Hay **un solo navegador a la vez**: si hay una
búsqueda, una importación o un relevamiento del sector en curso, lo otro responde 409.

**Tres bases SQLite**, todas junto a `leads.db` (la ruta la decide `--db`):
- `leads.db` (`storage/database.py`, `LeadDatabase`) contiene:
  - el historial: `search_runs` + `run_results`;
  - "Mis prospectos": `leads`;
  - el seguimiento: `prospect_status`, `prospect_events`, `prospect_notes`, `prospect_meta`, `manual_signals`;
  - los otros contactos (`prospect_contacts`; `key` normalizada evita repetidos; el texto pegado lo lee
    `pipeline/contacts.py`, sin visitar páginas; "buscar en su web" es `pipeline/site_contacts.py`: pocas páginas del
    sitio propio, robots.txt respetado, solo hosts públicos, y en los tests se inyecta `web_fetch` en `create_app`);
  - las listas (`prospect_lists`; cada prospecto está en una sola, `leads.list_id`) y las columnas del tablero de
    cada lista (`prospect_stages`).
- `deep.db` (`deep/store.py`): reseñas compradas, problemas clasificados, grupos de etiquetas, corridas y uso de
  Groq.
- `sector.db`: los negocios que releva el análisis del sector, separados de las búsquedas de prospectos.

**Migraciones en `LeadDatabase.__init__`**: la API abre la base en cada pedido (`open_db()`), así que las
migraciones corren cada vez y tienen que ser idempotentes. Siguen este patrón:
- `ALTER` que tolera "duplicate column";
- `INSERT … WHERE NOT EXISTS`;
- antes de un cambio de estructura, una copia entera al lado (`_backup_before_migrations` →
  `leads_backup_<fecha>_antes_de_<cambio>.db`), una sola aunque falten varios cambios.

Para verificar una migración se usa una copia de la base real (`sqlite3` en modo `?mode=ro` + `backup`), nunca
`data/` directamente. Los tests simulan bases viejas borrando lo nuevo (ver `old_database()` en
`tests/test_lists.py`).

**Estado de un prospecto**: es la `key` de una columna de **su** lista. La clave nunca cambia: renombrar una
columna cambia solo `label`. Si el prospecto no tiene fila en `prospect_status`, está en la columna de entrada de su
lista (`entry`, que no se borra). Mover un prospecto a otra lista mantiene la clave si esa lista la tiene (o una
columna con el mismo nombre); si no, lo deja en la de entrada y lo anota en `prospect_events`. Los avisos de
seguimiento (`pipeline/follow_up.py`) salen solo en columnas `open`. Cada cambio de columna o de lista suma un
evento al historial.

**Puntajes**: hay dos y no se mezclan.
- `pipeline/scoring.py`: lead score 0-100, "¿tiene web?".
- `pipeline/prospect_score.py`: necesidad × propensión (media geométrica) y cuadrantes. Un dato faltante no cuenta
  como 0: baja la confianza. Las quejas leídas en el análisis profundo entran por `pains=deep_store.pain_signals`.

**Análisis profundo** (`deep/pipeline.py`):
- Pasos: relevamiento → plan con tope de gasto → Apify → clasificación con Groq (`openai/gpt-oss-120b`, lotes de
  15) → unificación incremental de etiquetas → informe.
- Guarda cada lote apenas termina, así que se puede detener, reanudar o pasar al informe sin perder lo hecho.
- `deep/budget.py` lleva la cuenta del cupo diario de Groq, que Groq no informa.

**Inyección para tests**: `create_app()` (`api/app.py`) recibe `command_builder`, `import_command_builder`,
`deep_engine_factory` y `public_fetch`. Los tests los reemplazan por `tests/fake_scraper.py` y
`tests/fake_import.py` (mismo formato de log y mismo protocolo de parada que la CLI real) y por
`tests/deep_fakes.py`. `LeadDatabase` recibe `clock` para probar los avisos de 48 h. El fixture `make_client` está
en `tests/test_api.py`.

**Frontend** (`frontend/src`):
- `api.ts` concentra todos los tipos y llamadas. Es tolerante a una API más vieja; por ejemplo, una lista sin
  `stages` usa las columnas de siempre.
- Ruteo por hash en `App.tsx` (`#/busquedas/12`, `#/prospectos/<listId>`, `#/prospectos/seguimiento`,
  `#/sector/...`).
- Las pantallas se avisan cambios con eventos de `window` (`lpr:lists-changed`, `lpr:follow-ups-changed`).
- Las preferencias por navegador van en `localStorage` con prefijo `lpr.` (por ejemplo, las columnas colapsadas en
  `lpr.kanban.collapsed`).
- Los tests usan `mockApi()` de `test-utils.ts`: rutas `"MÉTODO /ruta"` → handler, y devuelve el registro de
  llamadas.

## Restricciones del proyecto

- **No se implementan** login de Google, endpoints internos, ni formas de evitar CAPTCHAs o la detección. Sin sesión,
  Maps muestra 5 reseñas; para leer más se usa Apify (con `personalData: false`). A Groq no se le mandan nombres de
  autores.
- `data/` tiene los datos reales del usuario. No modificar ni borrar sus `.db`: para pruebas o demos, trabajar sobre
  copias, por ejemplo con la API en otro puerto y `--db` apuntando a la copia.
- Las claves van solo en `.env`, que se lee con `settings.py`. `.env.example` se versiona y tiene que quedar vacío:
  lo controlan `tests/test_env_example.py` y el hook `pre-commit`.
- Si Maps deja de devolver un campo, los selectores están en `core/extractor.py` (`_PARSE_DETAIL_JS`). Para ver qué
  pasa, correr con `--show-browser -v`.
