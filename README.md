# Local Prospect Radar

Motor de prospección (CLI + interfaz visual) que extrae negocios locales de Google Maps por rubro y zona, detecta cuáles **no tienen sitio web propio**, les asigna un **lead score (0-100)** y exporta listas calificadas a Excel/CSV.

## Instalación

Requiere Python 3.11+.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
playwright install chromium
# Opcional: pip install playwright-stealth
```

## Interfaz visual

La interfaz sigue el manual de marca (`assets/manual_de_estilo.webp`): paleta Azul Marino `#0A2A66`, Naranja `#FF7A1A`, Turquesa `#22C7BE` y Gris Claro `#F4F6F8`, con Montserrat para títulos e Inter para texto. El tema está en `.streamlit/config.toml` y los logos en `assets/`.

Doble click en `iniciar_ui.bat` (o `.venv\Scripts\python.exe -m streamlit run app.py`) y se abre en http://localhost:8501.

- **Buscar prospectos**: rubros (vacío = 35 rubros comunes), zona (texto, coordenada + radio o bounding box), límite y opciones avanzadas. En modo coordenada se pega el punto tal cual se copia de Google Maps y un mapa muestra el radio y los puntos de búsqueda. Mientras corre muestra etiqueta en vivo, barras de búsquedas y resultados, actividad y un botón para detener.
- **Resultados**: el historial de búsquedas. Elegís una búsqueda, filtrás, marcás los negocios que te interesan y los guardás en Mis prospectos. Los que ya guardaste antes aparecen como "✓ Guardado". También se exportan los resultados a Excel/CSV o se borra la búsqueda del historial.
- **Mis prospectos**: solo lo que elegiste guardar. Filtros, exportación a Excel/CSV, mapa y opción de quitar prospectos (siguen disponibles en el historial).
- **Logs**: visor de los archivos de log con filtro de errores/advertencias y descarga.

## API (FastAPI)

Es la base del nuevo frontend: expone el motor por HTTP, con progreso en vivo.

```powershell
.venv\Scripts\python.exe -m gmaps_scraper.api          # o doble click en iniciar_api.bat
```

Queda en http://127.0.0.1:8000 (solo local) y la documentación interactiva en http://127.0.0.1:8000/docs.

| Endpoint | Qué hace |
|---|---|
| `POST /api/searches` | Lanza una búsqueda (rubros, zona de texto / coordenada / rectángulo, límite). Una a la vez: si hay otra en curso responde 409 |
| `GET /api/searches/{id}/events` | Progreso en vivo (SSE): `snapshot`, `progress`, `activity`, `result` y `done` |
| `POST /api/searches/{id}/stop` | Detención ordenada: termina la ficha en curso y conserva lo encontrado |
| `GET /api/searches`, `GET /api/searches/{id}`, `DELETE /api/searches/{id}` | Historial de búsquedas |
| `GET /api/searches/{id}/results` | Resultados con filtros (`min_score`, `only_no_web`, `category`, `saved`) |
| `POST /api/searches/{id}/save` | Guarda resultados elegidos en Mis prospectos |
| `GET /api/searches/{id}/export` | Exporta resultados a `xlsx` o `csv` |
| `GET /api/prospects`, `POST /api/prospects/remove`, `GET /api/prospects/export` | Mis prospectos |
| `GET /api/active` | Búsqueda en curso (para reengancharse tras recargar la página) |
| `GET /api/logs`, `GET /api/logs/tail` | Visor de logs |
| `GET /api/sector?run_ids=1,2` | **Análisis básico del sector** (sin costo ni IA): digitalización, reputación, rubros, temas y candidatos a dolor |
| `GET /api/integrations` | Qué claves están configuradas (Apify, Groq). Nunca devuelve las claves |
| `GET /api/config`, `GET /api/stats`, `GET /api/health` | Valores por defecto, métricas y estado |

Las búsquedas corren en un proceso aparte (la misma CLI de siempre), así que Playwright no comparte
el servidor y la búsqueda sobrevive a una recarga de la página. El log de la API queda en `logs/api.log`.
Streamlit sigue funcionando en paralelo mientras se construye el nuevo frontend.

## Zona y reputación

- **Zona:** se busca desde una **coordenada** (pegada de Google Maps) con un **círculo** (`radius_km`) o un **cuadrado** (`side_km`, lado centrado en el punto). También hay rectángulo (`bbox`) y texto.
- **Ratio de recomendación:** cada negocio trae su **histograma de estrellas** (cuántas reseñas de 1★ a 5★), de donde salen el **ratio de quejas** (1-2★) y el **ratio de recomendación** (4-5★), más hasta 10 **temas** que Google extrae de todas las reseñas y las pocas reseñas visibles. Suma ~3 s por negocio; se puede apagar con `with_reputation: false` (CLI: `--no-reputation`).
- **Sin sesión de Google solo se ven 5 reseñas.** Ordenar, buscar o pedir más exige iniciar sesión y no se esquiva. Para leer reseñas completas se usa un proveedor externo (Apify) en el análisis profundo del sector.

## Claves de API (`.env`)

Copiá `.env.example` como `.env` y completá `APIFY_TOKEN`, `GROQ_API_KEY` y `GROQ_MODEL`. El archivo está en `.gitignore` y **no se sube a git**. No pegues claves en chats ni en el código, y **nunca en `.env.example`** (ese sí se versiona: un test y un hook de git lo bloquean si trae valores).

## Análisis profundo del sector (Apify + Groq)

Para leer reseñas completas se usa un proveedor externo; Maps sin sesión solo muestra 5.

- **Apify** (`gmaps_scraper/providers/apify.py`): corre el actor oficial *Google Maps Reviews Scraper*. Se pide `reviewsSort: lowestRanking`, un `maxReviews` acotado (el actor viene en 10 millones), `reviewsOrigin: google` y `personalData: false` (sin nombres, fotos ni enlaces de autores). Costo medido: **USD 0,0006 por reseña + 0,00005 por corrida**; el plan gratuito (USD 5 al mes) alcanza para ~8.000 reseñas. Cada corrida lleva un tope duro de gasto (`maxTotalChargeUsd`).
- **Groq** (`gmaps_scraper/llm/client.py`): clasifica cada reseña en problemas que se resuelven con tecnología (no responden, turnos y esperas, precios e información, demoras, pagos, reclamos) o no (trato y calidad). Modelo elegido: **`openai/gpt-oss-20b`** (probado contra `gpt-oss-120b` y `qwen3.8-27b` con reseñas reales). El plan gratuito limita a **8.000 tokens por minuto**, así que el análisis masivo se dosifica.
- Prueba real: 115 reseñas negativas de 3 negocios → 2,4 minutos y USD 0,07 en total.

## Logs

Todo queda en `logs/` (rotativos, 2 MB × 5 archivos, nivel DEBUG con tracebacks completos):

| Archivo | Contenido |
|---|---|
| `logs/scraper.log` | Log detallado de la CLI (cada búsqueda, lead, reintento y error) |
| `logs/ui.log` | Acciones de la interfaz (inicio/fin/detención de corridas) |
| `logs/runs/scrape_AAAAMMDD_HHMMSS.log` | Salida completa de cada corrida lanzada desde la interfaz |

## Uso por línea de comandos

```powershell
# Búsqueda textual simple (una sola búsqueda, hasta ~120 resultados)
python -m gmaps_scraper.main scrape --category "odontologos" --location "Palermo, Buenos Aires" --limit 50

# Grid search: geolocaliza la zona y la barre con puntos cada 1.2 km en un radio de 3 km
python -m gmaps_scraper.main scrape -c "odontologos" -l "Palermo, Buenos Aires" --radius-km 3 --limit 300

# Grid search desde una coordenada pegada de Google Maps (también acepta links de Maps o grados/min/seg)
python -m gmaps_scraper.main scrape -c "barberias" --coord "-31.4135, -64.1811" --radius-km 2 --limit 100

# Grid search por lat/lon separados o bounding box
python -m gmaps_scraper.main scrape -c "veterinarias" --lat -34.5875 --lon -58.425 --radius-km 2
python -m gmaps_scraper.main scrape -c "gimnasios" --bbox "-34.60,-34.57,-58.44,-58.40"

# Ver el navegador mientras trabaja (útil para depurar selectores)
python -m gmaps_scraper.main scrape -c "cafeterias" -l "Belgrano, CABA" --show-browser -v

# Exportar leads prioritarios (sin dominio propio y score >= 70)
python -m gmaps_scraper.main export --min-score 70 --no-website-only --output leads_prioritarios.xlsx

# Resumen de la base
python -m gmaps_scraper.main stats

# Reclasificar webs y recalcular scores de toda la base (tras cambiar reglas en config.py)
python -m gmaps_scraper.main rescore
```

Los datos viven en `data/leads.db` (SQLite):

- `search_runs` + `run_results`: cada búsqueda y lo que trajo (el historial). Solo se descarta lo que cae fuera de la zona pedida y los duplicados dentro de la misma búsqueda.
- `leads`: **Mis prospectos**, solo lo que se eligió guardar. `export`, `stats` y `rescore` trabajan sobre esta tabla.

Desde la CLI, `scrape` registra la búsqueda en el historial sin tocar Mis prospectos; con `--save-all` guarda además todos los resultados.

## Estructura

```
gmaps_scraper/
├── config.py             # Timeouts, locale, listas de dominios sociales/agregadores
├── models.py             # WebsiteType, LeadRecord (pydantic)
├── core/
│   ├── grid.py           # Grillas por centro+radio o bounding box, URLs de búsqueda
│   ├── browser.py        # Playwright + locale es-AR + stealth opcional + reintentos
│   └── extractor.py      # Consentimiento, scroll del feed, parseo del panel de detalle
├── pipeline/
│   ├── classifier.py     # none / social_media / aggregator / custom_domain
│   ├── scoring.py        # Lead score según el PRD
│   └── deduplicator.py   # IDs, normalización de teléfono/nombre, feature id de Maps
├── storage/
│   └── database.py       # SQLite (historial de búsquedas, prospectos) + exportación .xlsx/.csv
├── analysis/             # Análisis básico del sector
├── settings.py           # Claves de API desde .env
├── api/                  # API FastAPI: rutas, esquemas y ejecución de búsquedas con progreso (SSE)
├── progress.py           # Traduce el log de la CLI a eventos de progreso
├── zone.py               # Descripción de zona y rubros, compartidos por la CLI y la API
└── main.py               # CLI (scrape, export, stats)
```

## Lead score

| Criterio | Puntos |
|---|---|
| Sin web / Redes sociales / Agregador o subdominio de plataforma / Dominio propio | +50 / +45 / +30 / 0 |
| Reseñas > 100 / 30-100 / 5-29 / < 5 | +25 / +15 / +5 / −10 |
| Teléfono disponible | +15 |
| Rating > 4.0 | +10 |

El resultado se acota a 0-100. Los subdominios gratuitos de constructores web, tiendas y apps de turnos (`minegocio.wixsite.com`, `x.mitiendanube.com`, `x.vercel.app`, `x.cloxsy.com`…) cuentan como agregador, porque el negocio no tiene dominio propio. La lista está en `PLATFORM_HOSTS` (`config.py`).

## Resiliencia

- **Consentimiento de cookies**: si Google muestra el diálogo, se hace click en "Rechazar todo" (o "Aceptar todo" como fallback).
- **Scroll trabado**: tras 3 scrolls sin tarjetas nuevas se hace un mini scroll hacia arriba y se reintenta (hasta 3 veces).
- **Fichas que no abren**: 3 reintentos con backoff; si siguen fallando, la ficha se abre en una pestaña nueva.
- **Teléfono**: se lee de `data-item-id="phone:tel:…"`, con fallback a `aria-label` y texto visible.
- **Duplicados**: por feature id de Maps, teléfono normalizado, nombre+dirección y nombre+coordenadas.

## Tests

```powershell
pytest
```

Los tests cubren clasificación, scoring, grilla, deduplicación, parseo de campos y base de datos. No abren el navegador.

## Notas

- Google cambia el DOM de Maps con frecuencia. Si un campo deja de extraerse, revisá los selectores en `core/extractor.py` (`_PARSE_DETAIL_JS`) usando `--show-browser -v`.
- Los Términos de Servicio de Google restringen el scraping automatizado. Usá la herramienta con volúmenes moderados y respetá la normativa de datos personales y de comunicaciones comerciales (en Argentina, Ley 25.326 y el Registro "No Llame") cuando contactes a los leads.
