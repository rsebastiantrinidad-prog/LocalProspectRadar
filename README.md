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

## Frontend (React)

Interfaz nueva, solo PC y en modo oscuro (`frontend/`, React + Vite + TypeScript). Requiere Node 20+.

- **Buscar negocios** (pantalla principal): pegás una coordenada, hacés clic en el mapa o tocás **"📍 Usar mi ubicación"** (el navegador te pide permiso; en una PC suele ser aproximada, así que se puede corregir con un clic en el mapa; solo funciona en localhost o https), elegís el radio y ves el círculo y los puntos que se van a recorrer antes de buscar. Al lanzar la búsqueda te lleva a sus resultados.
- **Búsquedas**: todas las búsquedas quedan guardadas con sus resultados. Cada una se abre con su mapa (color según la web: sin web, solo redes, agregador, dominio propio) y una tabla con teléfono, rating, % de quejas y de recomendación y la prioridad de prospección (ver abajo), ordenada por prioridad y filtrable por tipo de prospecto; en vivo mientras corre. Al buscar se puede pedir un rango de reseñas y de estrellas (por ejemplo, 60 a 250 reseñas y 3,5 a 4,5 ★). Filtros, guardar en Mis prospectos, exportar a Excel/CSV, repetir, **ponerle un nombre** (para encontrarla después, por ejemplo "Ferreterías · criterio nuevo"; vacío vuelve a mostrar la zona) o eliminar del historial.
- **Mis prospectos**: tablero Kanban; cada lista arranca con seis columnas (Pendiente, Contactado, Propuesta enviada, Cerrado, Rechazado, Freezado). Se arrastran las tarjetas; cada prospecto tiene ficha con contacto, notas e historial de cambios. Exporta a Excel/CSV con estado, prioridad, tags, fecha de recontacto y última nota.
  - **Listas (solapas)**: los prospectos se organizan en listas (por zona, por rubro, como quieras), cada una con nombre y descripción. Arriba del tablero hay una solapa por lista, con su cantidad, más "Todas" y "＋ Nueva lista"; desde "Editar lista" se renombra o se borra. Cada prospecto está en **una sola** lista: al guardar desde una búsqueda, el panel del sector o "Agregar prospecto" se elige en cuál (se propone la última que usaste). Si un negocio ya estaba guardado en otra lista, se actualizan sus datos pero no se muda sin preguntarte ("Moverlo a…"). Desde su ficha se puede pasar a otra lista: se mueve con sus notas, prioridad, tags y seguimiento, y queda en su historial (sigue en su columna si la otra lista la tiene, o una que se llame igual; si no, queda en la de entrada de esa lista). Borrar una lista con prospectos pide a qué lista pasan (o confirmar que se borran con ella); la única lista no se puede borrar. Al actualizar, los prospectos que ya existían quedaron en "General" y antes se guardó una copia de la base (`data/leads_backup_<fecha>_antes_de_listas.db`).
  - **Agregar un prospecto puntual**: el botón "Agregar prospecto" pega el link de la ficha de Maps (el que copia "Compartir") y lo trae con datos reales — rating, reseñas, teléfono, perfil de Maps —, igual que si hubiera salido de una búsqueda; no es un formulario a mano. Sirve para el que identificás vos por fuera del radar (una recomendación, por ejemplo). Si ya estaba guardado, actualiza sus datos sin tocar su estado ni sus notas. Mientras hay una búsqueda o un análisis del sector en curso, queda bloqueado (responde 409): el buscador de Maps corre de a uno.
  - **Mensajes guardados de cada lista**: con el botón "Mensajes" (arriba del tablero de una lista) se guardan plantillas para WhatsApp, mail o los dos, con nombre, asunto (si va por mail) y el texto (hasta 4.000 caracteres). El texto lleva datos que se completan con cada prospecto: `{nombre}` (como lo diría una persona), `{rubro}`, `{direccion}`, `{rating}`, `{reseñas}`, `{propuesta}`, `{mi_nombre}` y `{mi_empresa}` (se insertan con un clic). Se ordenan, se editan, se borran y se copian de otra lista (los que ya están iguales se saltean). Se usan desde la ficha: "Mensaje sugerido" → **"De la lista"** muestra el elegido ya completado; se puede retocar para ese envío, copiar, abrir WhatsApp (con el WhatsApp de sus contactos o su celular) o el mail (con su mail, asunto y texto) y anotar que se lo mandaste. Si a un prospecto le falta un dato, avisa y deja la `{variable}` a la vista. La descripción de la lista admite hasta 1.000 caracteres.
  - **Columnas propias de cada lista**: con el botón "Columnas" (arriba del tablero de una lista) se ordenan (↑ ↓), se renombran, se les cambia el color, se marcan **abiertas** (siguen en curso: piden seguimiento) o **cerradas** (ya hay una decisión: no avisan), se agregan (hasta 12) y se borran. Los cambios se guardan al momento. Renombrar o reordenar no cambia a nadie de lugar: el estado guardado es una clave fija de la columna, no su nombre. Una columna por lista es la **de entrada** (al principio, "Pendiente"): ahí caen los nuevos; se puede renombrar y mover, pero no borrar. Borrar una columna con prospectos pide a qué columna pasan, y queda en el historial de cada uno. En "Todas" se ven las columnas de todas las listas unidas, y una tarjeta solo se puede soltar en una columna que su lista tenga. Cada columna se puede **colapsar** (‹) para no verla: queda una franja angosta con su nombre y su cantidad, que sigue recibiendo tarjetas; eso se recuerda en el navegador, por lista. Al actualizar, cada lista recibió las seis de siempre con las mismas claves (nadie cambió de columna) y antes se guardó una copia de la base (`data/leads_backup_<fecha>_antes_de_columnas.db`).
  - **Otros contactos**: en la ficha, además del teléfono de Maps, se cargan mails, WhatsApp, teléfonos, Instagram, Facebook o web, con "de quién es" (el dueño, administración). Cada uno tiene su botón: escribir, llamar, abrir WhatsApp o la página. **"Pegar datos de su página"**: abrís su Facebook (o un directorio, o un mensaje), copiás la parte con sus datos y la pegás; la app lee el texto (no visita ninguna página), te muestra lo que encontró y elegís qué sumar. Reconoce mails, teléfonos (un celular +54 9 o uno que dice WhatsApp queda como WhatsApp, y el mismo número escrito de dos formas cuenta una vez), links y @usuarios, e ignora direcciones, precios y CUIT. **"Buscar mail en su web"** (solo si tiene sitio propio: el de Maps o uno cargado a mano): lee la página de inicio y hasta 3 de "Contacto" / "Nosotros" del mismo sitio, respetando su robots.txt, y propone los mails (enlaces, texto y datos estructurados, también los escritos como "info [at] …"), los teléfonos de enlaces, el WhatsApp y las redes que enlaza; descarta los que no son de contacto (archivos, servicios del armador del sitio, ejemplos) y los números sueltos del texto (precios, CUIT). Tarda unos segundos. No lee redes sociales ni sitios que arman el contenido con JavaScript. La tarjeta muestra "✉ mail" cuando ya tiene uno; el buscador y el Excel (columnas `mails` y `otros_contactos`) los incluyen.
  - **Buscador**: busca en nombre, teléfono, dirección, tags y **todas las notas** (no solo la última), sin distinguir mayúsculas ni tildes. Si escribís un número (3 dígitos o más, con o sin espacios y guiones), compara solo los dígitos contra el teléfono y los números anotados en las notas: con los últimos 4 dígitos (`1678`) encuentra `0351 555-1678` y `+54 9 351 555 1678`. En la búsqueda numérica la dirección no cuenta. Sirve para encontrar a alguien que te contesta desde otro número, anotándolo en una nota.
  - **Prioridad y tags** (v1.1): prioridad a mano (alta, media, baja; distinta del puntaje automático) y tags libres, con sugerencias de los ya usados. Filtros por prioridad y por tag; en cada columna van primero los de prioridad alta.
  - **Seguimiento** (v1.1): en los prospectos de columnas abiertas (las de siempre: pendiente, contactado, propuesta) avisa cuando pasaron más de 48 h sin una nota (o sin mover la tarjeta) y cuando llega la fecha de "volver a contactar" que agendaste (mañana, en 3 días, en una semana o el día que elijas). Con una fecha agendada a futuro, el aviso de 48 h no molesta. El aviso se ve en la tarjeta, arriba del tablero ("ver solo esos"), en el menú (un globito con la cantidad) y al abrir la app.
- **Mensaje sugerido** (v1.1): desde los resultados de una búsqueda o la ficha de un prospecto, en dos pasos. El **primer mensaje** no vende: es corto (se lee de una pasada), habla de lo que destacan sus clientes en las reseñas positivas (si puede, con una frase textual de un cliente que elogia algo concreto; nunca una con chicana como "tienen de todo, menos simpatía"), nombra en una línea lo que le falta y termina con una pregunta fácil de contestar ("¿te muestro cómo quedaría? es sin costo"). Sin reseñas para citar usa los temas de Maps que no son ambiguos (surtido, atención; "precios" no, porque también sale en quejas) o su rating. El **segundo**, para cuando responde, lleva el link de la propuesta (editable y recordado). Nombres como los diría una persona (sin "SAS", ni lo que va entre paréntesis o después de un guion). Se corrige a mano, se elige otra cita, se copia o se abre en WhatsApp si el teléfono es un celular; en Mis prospectos se puede dejar anotado cada paso.
- **Menú colapsable** (v1.1): para trabajar con la pantalla dividida, el menú se reduce a íconos (y lo recuerda).
- **Análisis del sector**: independiente de las búsquedas. Se elige rubro y zona; releva sus propios negocios en Maps y analiza las reseñas negativas de los más quejados (ver más abajo). El **Panel** cruza todo lo capturado en todos los análisis: filtros por rubro, período, estrellas, presencia web, gravedad y tema; indicadores; lecturas automáticas ("lo que dicen los datos"); mapa de calor tema × rubro; dolores más extendidos; de los dolores a las soluciones (con cuántos negocios sin web propia los sufren); evolución; dispersión de negocios (quejas vs. dolores resolubles) y la evidencia textual de cada cruce. Cada gráfico se puede ver como tabla.
- Mapa: Leaflet + OpenStreetMap (sin claves).

```powershell
cd frontend
npm install          # la primera vez
npm run build        # deja el sitio en frontend/dist
```

Con el build hecho, la API sirve la interfaz en http://127.0.0.1:8000 (levantar la API como se explica abajo). Para desarrollar con recarga en caliente: API corriendo y `npm run dev` dentro de `frontend` (http://localhost:5173; las llamadas a `/api` pasan a la API). Tests: `npm test`.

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
| `PATCH /api/searches/{id}` | Le pone un nombre a la búsqueda (`label`); vacío = vuelve a mostrar la zona |
| `GET /api/searches/{id}/results` | Resultados con filtros (`min_score`, `only_no_web`, `category`, `saved`) |
| `POST /api/searches/{id}/save` | Guarda resultados elegidos en una lista de Mis prospectos (`list_id`; sin lista = la primera). Los que ya estaban en otra lista vuelven en `elsewhere` y no se mudan salvo `move_existing` |
| `GET /api/searches/{id}/export` | Exporta resultados a `xlsx` o `csv` |
| `GET /api/prospects`, `POST /api/prospects/remove`, `GET /api/prospects/export` | Mis prospectos (con estado, desde cuándo está en esa columna y la última nota con su fecha) |
| `GET`/`POST /api/prospect-lists`, `PATCH`/`DELETE /api/prospect-lists/{id}` | Listas de Mis prospectos (con cuántos tiene cada una y sus columnas). Borrar una con prospectos pide `move_to` (a qué lista pasan) o `delete_prospects=true` |
| `POST /api/prospect-lists/{id}/templates`, `PATCH`/`DELETE …/templates/{t}`, `PUT …/templates/order`, `POST …/templates/copy` | Mensajes guardados de una lista: crear, editar, borrar, ordenar y copiar de otra (`from_list_id`, `ids` opcional). Vienen con cada lista en `templates` |
| `POST /api/prospect-lists/{id}/stages`, `PATCH`/`DELETE /api/prospect-lists/{id}/stages/{stage_id}`, `PUT /api/prospect-lists/{id}/stages/order` | Columnas del tablero de una lista: agregar, renombrar / color / abierta-cerrada, borrar (con prospectos pide `move_to`, otra columna de la lista; la de entrada no se borra) y ordenar (se mandan todas, en el orden nuevo) |
| `POST /api/prospects/move` | Pasa prospectos a otra lista con todo lo suyo (queda en su historial) |
| `POST /api/prospects/import` | Agrega (o actualiza) un negocio puntual a partir del link de su ficha de Maps, sin pasar por una búsqueda. 409 si hay una búsqueda o un análisis del sector en curso; 422 si el link no se pudo leer |
| `GET /api/prospects/{id}`, `PATCH /api/prospects/{id}`, `GET /api/prospects/{id}/events` | Un prospecto; mover de columna, prioridad (`priority`), tags (`tags`), fecha de volver a contactar (`next_contact`) e Instagram; historial de cambios de estado |
| `GET /api/prospects/follow-ups` | Prospectos que piden seguimiento hoy: `due` (llegó la fecha agendada) y `stale` (más de 48 h sin novedades) |
| `GET`/`POST /api/prospects/{id}/contacts`, `DELETE /api/prospects/{id}/contacts/{c}`, `POST …/contacts/parse`, `POST …/contacts/import` | Otros contactos del prospecto. `parse` lee un texto pegado y devuelve lo que encuentra (marcando lo que ya está) sin guardar; `import` suma los elegidos (`source`: `pegado` o `web`); `POST …/contacts/from-web` lee su sitio propio y devuelve lo que encuentra, sin guardar |
| `GET`/`POST /api/prospects/{id}/notes`, `PATCH /api/prospects/{id}/notes/{nota}` | Historial de notas con fecha (la más nueva primero); editar una nota conserva cuándo se escribió y registra cuándo se corrigió |
| `GET /api/active` | Búsqueda en curso (para reengancharse tras recargar la página) |
| `GET /api/logs`, `GET /api/logs/tail` | Visor de logs |
| `GET /api/sector?run_ids=1,2` | **Análisis básico del sector** (sin costo ni IA): digitalización, reputación, rubros, temas y candidatos a dolor |
| `POST /api/zone/preview` | Zona a recorrer (forma, puntos de la grilla y cantidad de búsquedas) para dibujarla antes de buscar |
| `GET /api/integrations` | Qué claves están configuradas (Apify, Groq), si Groq cortó por cupo diario (`quota`) y cuánto queda estimado (`budget`). Nunca devuelve las claves |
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
- **Groq** (`gmaps_scraper/deep/classifier.py`): detecta los **problemas** de cada reseña negativa (no soluciones): tema (trato, esperas, organización, precios, calidad, negligencia, comunicación, higiene, posventa, honestidad), una etiqueta concreta ("turno no respetado"), gravedad 1-3 y la **cita textual** (el modelo devuelve números de oración y la cita se arma con el texto exacto; sin cita no hay problema). Modelo: **`openai/gpt-oss-120b`** (el 20b daba etiquetas genéricas). Lotes de **15 reseñas por llamada**: con más el modelo se vuelve perezoso.
- **Rendimiento medido** (plan gratuito de Groq, 8.000 tokens/minuto): ~38 reseñas por minuto, ~230 tokens por reseña, 100% de problemas con cita. El cupo es el cuello de botella: el tier Developer de Groq lo multiplica y el clasificador se adapta solo al límite de la cuenta.
- **Unificación** (`deep/merge.py`): las etiquetas parecidas se agrupan por rubro y tema ("no atienden teléfono", "no contestan llamadas" → un problema). Es incremental: los grupos se guardan y solo se envían las etiquetas nuevas.
- **Informe** (`deep/aggregate.py`): por problema, cuántos **negocios** lo sufren (amplitud) y en cuántas **reseñas** aparece, con su alcance (`sector`, `varios`, `concentrado`, `un negocio`), gravedad, recencia, variantes y citas de negocios distintos.
- **Base propia** `data/deep.db` (SQLite, aparte de `leads.db`): reseñas, problemas, grupos de etiquetas y corridas. Nada se paga ni se analiza dos veces; detener o una caída no pierde lo hecho. No guarda datos de los autores.

| Endpoint | Para qué |
|---|---|
| `POST /api/sector/deep/estimate` | Con rubro, coordenada, radio y cantidad de casos: costo máximo, reseñas máximas y minutos estimados. No gasta |
| `POST /api/sector/deep` | Inicia con `max_cost_usd` confirmado: releva los negocios en Maps (base aparte `data/sector.db`), elige los más quejados y, si el gasto no alcanza, deja afuera los menos quejados. El buscador de Maps corre de a uno: si hay una búsqueda en curso devuelve 409 |
| `GET /api/sector/dashboard`, `POST /api/sector/evidence` | Datos del panel (todos los análisis juntos) y las citas que respaldan un cruce. Cada negocio trae hasta qué día llegan sus reseñas (`fetched_at`: el último período queda "en curso") y si ya está en Mis prospectos |
| `POST /api/sector/prospects` | Lleva negocios del panel a Mis prospectos con lo que vio el buscador de Maps (web, teléfono, rating). Los nuevos arrancan "pendiente"; los que ya estaban no pierden su estado |
| `POST /api/sector/context` | Datos públicos del rubro y su zona para cruzar con las reseñas (ver abajo) |
| `GET /api/sector/deep`, `GET /api/sector/deep/{id}` | Corridas, progreso por etapa e informe |
| `POST /api/sector/deep/{id}/stop` | Detiene y arma un informe parcial con lo ya analizado |
| `POST /api/sector/deep/{id}/skip` | **Pasar al informe** sin esperar el cupo de Groq: corta la clasificación y arma el informe con lo ya clasificado. Si no hay cupo, la unificación de etiquetas también queda para después (no se guardan grupos a medias). Lo pendiente se completa con "Reanudar" |
| `POST /api/sector/deep/{id}/resume` | **Reanuda** un análisis detenido, interrumpido o con error: mismos negocios (no vuelve a relevar en Maps), baja solo las reseñas que falten, clasifica las pendientes y suma el gasto a lo ya hecho. En la pantalla es el botón "Reanudar análisis" |
| `GET /api/sector/deep/{id}/problem?theme=&problem=` | Toda la evidencia de un problema (citas con negocio, estrellas y fecha) |

### Cupo diario de Groq

El plan gratuito de Groq tiene un cupo de **200.000 tokens por día** para `gpt-oss-120b`, que se recarga de a poco
(~8.300 tokens por hora), no a una hora fija. Groq no informa cuánto queda, así que la app lleva la cuenta
(`deep/budget.py`, tablas `llm_usage` y `llm_limits` en `deep.db`): cada llamada registra lo que Groq descuenta
(el prompt más el máximo de respuesta pedido, ~290 tokens por reseña en lotes de 15) y cada corte de Groq
("Used 199241") calibra la cuenta.

- **Antes de empezar**, la estimación dice si el análisis entra en el cupo de hoy. Si no entra, avisa cuánto
  tardaría lo que falta, a qué hora entraría completo y propone achicarlo (menos negocios o menos reseñas por
  negocio) para no pagar en Apify reseñas que no se van a poder leer.
- **Si se acaba durante un análisis**, queda en pausa visible (cuenta regresiva, ritmo real, aviso en la barra
  lateral y en todas las pantallas) y sigue solo a medida que se recarga el cupo. Esperar no gasta reintentos: no
  se pierden lotes. Detener corta al instante; lo pendiente se clasifica la próxima vez.

### Datos públicos para cruzar

En el panel se activan como checks ("Cruzar con datos públicos"). Son fuentes abiertas y sin clave
(`gmaps_scraper/public/`); se descargan la primera vez (~10 MB) y se guardan en `data/public/`:

- **Precios del rubro**: IPC del INDEC por región y capítulo (datos.gob.ar, mensual). Compara cuánto subieron los precios del capítulo que corresponde al rubro contra la inflación general de la región, y lo cruza con las quejas de precios.
- **Mercado en la zona**: establecimientos productivos del CEP XXI (Ministerio de Economía, por departamento y actividad CLAE; último año publicado: 2022). Cuenta los locales del rubro **con empleados registrados**: los monotributistas sin empleados no figuran, así que el mercado real es más grande.
- La zona sale de la API **Georef** (datos.gob.ar) con el centro de los negocios de cada rubro. El rubro se traduce a su actividad CLAE y a su capítulo del IPC con una tabla (`public/rubros.py`); si no está, se buscan actividades por nombre.

No hay una API pública con quejas por rubro para pymes: Defensa del Consumidor publica informes en PDF, las cámaras empresarias (CAME, Cámara de Comercio y Bolsa de Comercio de Córdoba) publican informes sin API, y el INTA trabaja datos agropecuarios.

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

# Solo negocios con un rango de reseñas en Google (los de afuera se descartan desde la lista, sin abrir su ficha;
# --limit cuenta solo los que entran en el rango; --max-reviews 0 = sin tope)
python -m gmaps_scraper.main scrape -c "ferreterias" --coord "-31.4135, -64.1811" --radius-km 3 --min-reviews 60 --max-reviews 250
# ...y/o un rango de estrellas (3.5 a 4.5 deja afuera a los impecables y a los de muy mala fama)
python -m gmaps_scraper.main scrape -c "ferreterias" --coord "-31.4135, -64.1811" --radius-km 3 --min-rating 3.5 --max-rating 4.5

# Grid search por lat/lon separados o bounding box
python -m gmaps_scraper.main scrape -c "veterinarias" --lat -34.5875 --lon -58.425 --radius-km 2
python -m gmaps_scraper.main scrape -c "gimnasios" --bbox "-34.60,-34.57,-58.44,-58.40"

# Ver el navegador mientras trabaja (útil para depurar selectores)
python -m gmaps_scraper.main scrape -c "cafeterias" -l "Belgrano, CABA" --show-browser -v

# Agregar un negocio puntual a Mis prospectos a partir del link de su ficha de Maps (sin pasar por una búsqueda)
python -m gmaps_scraper.main import-url "https://maps.app.goo.gl/XXXXXXXX" --list-id 2   # --list-id opcional: en qué lista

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
├── deep/                 # Análisis profundo: oraciones, clasificador, descarga, unificación, informe, base (deep.db)
├── public/               # Datos públicos para cruzar (INDEC, CEP XXI, Georef) con caché en disco
├── providers/            # Apify
├── llm/                  # Cliente de Groq (API compatible con OpenAI)
├── settings.py           # Claves de API desde .env
├── api/                  # API FastAPI: rutas, esquemas y ejecución de búsquedas con progreso (SSE)
├── progress.py           # Traduce el log de la CLI a eventos de progreso
├── zone.py               # Descripción de zona y rubros, compartidos por la CLI y la API
└── main.py               # CLI (scrape, export, stats)

frontend/                 # Interfaz React (Vite + TypeScript), solo PC y modo oscuro
└── src/
    ├── api.ts            # Tipos y llamadas a la API
    ├── App.tsx           # Estructura, navegación y estado de las integraciones
    ├── search/           # Buscar negocios: mapa, formulario, progreso en vivo y resultados
    ├── deep/             # Análisis profundo: nuevo análisis, progreso, informe y evidencia
    └── sector/           # Panel del sector: filtros, gráficos, lecturas y datos públicos
```

## Lead score

| Criterio | Puntos |
|---|---|
| Sin web / Redes sociales / Agregador o subdominio de plataforma / Dominio propio | +50 / +45 / +30 / 0 |
| Reseñas > 100 / 30-100 / 5-29 / < 5 | +25 / +15 / +5 / −10 |
| Teléfono disponible | +15 |
| Rating > 4.0 | +10 |

El resultado se acota a 0-100. Los subdominios gratuitos de constructores web, tiendas y apps de turnos (`minegocio.wixsite.com`, `x.mitiendanube.com`, `x.vercel.app`, `x.cloxsy.com`…) cuentan como agregador, porque el negocio no tiene dominio propio. La lista está en `PLATFORM_HOSTS` (`config.py`).

## Prioridad de prospección (necesidad × propensión)

El lead score de arriba dice "no tiene web". La prioridad intenta decir "probablemente necesite una solución digital
**y** la compre" (`gmaps_scraper/pipeline/prospect_score.py`). Son dos puntajes de 0 a 100, cada uno con su confianza
y su "por qué" (se ve en la ficha del prospecto):

| Necesidad digital | Peso | Propensión a comprar | Peso |
|---|---|---|---|
| Web: sin web / solo redes / agregador / propia | 45 | Actividad reciente (reseñas nuevas; fase 2, todavía sin medir) | 25 |
| Perfil de Maps incompleto (sin horarios cuenta doble, sin "Acerca de", sin reservas/pedidos/menú) | 20 | Presencia digital: usa Instagram o una plataforma (más que no tener nada) | 25 |
| Quejas por información mal cargada (horarios, cerrado, dirección) | 15 | Responde reseñas | 15 |
| Quejas que se resuelven con tecnología (análisis profundo) | 20 | Movimiento: cantidad de reseñas (las cadenas enormes puntúan menos) | 15 |
| | | Celular / WhatsApp > fijo > sin teléfono | 15 |
| | | Rating | 5 |

- **Prioridad** = media geométrica de los dos: si uno es casi cero, la prioridad cae aunque el otro sea alto.
- **Tipo de prospecto** (umbral 50): *Cliente ideal* (necesita y compraría), *Hay que educarlo* (necesita, poca
  predisposición), *Venta de mejora* (ya es digital), *Descartar*.
- Una señal sin dato no cuenta como cero: no suma ni resta y baja la confianza. El perfil de Maps se lee en las
  búsquedas nuevas (las anteriores no lo tienen: repetirlas lo completa); las quejas, del análisis profundo.
- **Instagram (casilla manual)**: en la ficha se marca si su Instagram está activo, poco activo o no tiene. Pisa lo
  que muestra Maps y recalcula la propensión al instante.
- "Reclamar esta empresa" ya no se le muestra a un visitante sin sesión, así que el negocio "reclamado" no se usa.
- Los pesos son una hipótesis inicial: la idea es ajustarlos con los resultados del tablero (quién cerró y quién no).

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
