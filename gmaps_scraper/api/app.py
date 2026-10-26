"""Aplicación FastAPI: búsquedas, resultados, prospectos, exportación, logs y progreso en vivo (SSE)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Callable, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from gmaps_scraper.api.deep import DeepRunner, load_sector_rows, register_deep_routes
from gmaps_scraper.api.import_runner import ImportCommandBuilder, PlaceImportError, default_import_command, run_import
from gmaps_scraper.api.runner import SearchRunner
from gmaps_scraper.pipeline.contacts import clean_contact, extract_contacts
from gmaps_scraper.pipeline.site_contacts import PageFetcher, SiteError, find_site_contacts, http_page, is_social
from gmaps_scraper.proc import CommandBuilder, default_command
from gmaps_scraper.api.schemas import (
    ContactIn,
    ContactOut,
    ContactParsedOut,
    ContactParseIn,
    ContactsImportIn,
    ContactsImportOut,
    WebContactsIn,
    WebContactsOut,
    IdsIn,
    ImportPlaceIn,
    ListDeletedOut,
    MoveIn,
    ProspectListIn,
    ProspectListOut,
    ProspectListUpdateIn,
    SaveIn,
    LeadOut,
    LogFileOut,
    LogTailOut,
    NoteIn,
    NoteOut,
    ProspectEventOut,
    FollowUpsOut,
    ProspectUpdateIn,
    RemovedOut,
    SavedOut,
    SearchIn,
    SearchLabelIn,
    SearchOut,
    StageDeletedOut,
    StageIn,
    StageOrderIn,
    StageUpdateIn,
    StatsOut,
    TemplateCopyIn,
    TemplateIn,
    TemplateOrderIn,
    TemplatesCopiedOut,
    TemplateUpdateIn,
    ZonePreviewIn,
)
from gmaps_scraper.config import (
    DEFAULT_CATEGORIES,
    DEFAULT_DB_PATH,
    DEEP_DB_PATH,
    DEFAULT_ZOOM,
    FRONTEND_DIST,
    GRID_STEP_KM,
    LOG_DIR,
    MAX_FEED_RESULTS,
    RUNS_DIR,
)
from gmaps_scraper.analysis.sector import analyze_sector
from gmaps_scraper.core.grid import grid_from_bbox, grid_from_center
from gmaps_scraper.deep.pipeline import DeepAnalysis
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.logging_setup import setup_logging
from gmaps_scraper.progress import WEB_LABELS
from gmaps_scraper.settings import get_setting, is_configured
from gmaps_scraper.deep.classifier import QUOTA
from gmaps_scraper.public.cache import Fetcher, PublicCache, http_get
from gmaps_scraper.public.context import PublicContext
from gmaps_scraper.storage.database import LeadDatabase, leads_to_bytes
from gmaps_scraper.zone import normalize_categories

log = logging.getLogger("gmaps_scraper.api")

PREVIEW_MAX_POINTS = 2000  # suficientes para dibujar; el total va aparte
PROBLEM_RE = re.compile(r"\b(WARNING|ERROR|CRITICAL)\b")
LOG_LINE_START_RE = re.compile(r"^\d{2}:\d{2}:\d{2}|^\d{4}-\d{2}-\d{2}")
MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _download(data: bytes, fmt: str, stem: str) -> Response:
    name = f"{stem}_{datetime.now():%Y%m%d_%H%M}.{fmt}"
    return Response(data, media_type=MEDIA_TYPES[fmt], headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _filter_rows(
    rows: list[dict], min_score: int, only_no_web: bool, category: Optional[str], saved: Optional[bool],
    min_negative_ratio: Optional[float] = None,
) -> list[dict]:
    out = []
    for r in rows:
        if r["lead_score"] < min_score:
            continue
        if min_negative_ratio is not None:
            ratio = (r.get("reputation") or {}).get("negative_ratio")
            if ratio is None or ratio < min_negative_ratio:
                continue
        if only_no_web and r["website_type"] == "custom_domain":
            continue
        if category and r["query_category"].lower() != category.lower():
            continue
        if saved is not None and bool(r.get("saved")) != saved:
            continue
        out.append(r)
    return out


def _log_files(log_dir: Path) -> list[Path]:
    files = list(log_dir.glob("*.log*")) + list((log_dir / "runs").glob("*.log"))
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def site_of(prospect: dict) -> Optional[str]:
    """Su sitio propio: la web de Maps si no es una red social, o la primera web cargada a mano."""
    web = prospect.get("raw_website")
    if web and prospect.get("website_type") in ("custom_domain", "aggregator") and not is_social(web):
        return web
    return next((c["value"] for c in prospect.get("contacts") or [] if c["kind"] == "web"), None)


def create_app(
    db_path: Path | str = DEFAULT_DB_PATH,
    runs_dir: Path | str = RUNS_DIR,
    log_dir: Path | str = LOG_DIR,
    frontend_dir: Path | str = FRONTEND_DIST,
    command_builder: CommandBuilder = default_command,
    import_command_builder: ImportCommandBuilder = default_import_command,
    import_timeout_s: float = 90.0,
    configure_logging: bool = True,
    stop_grace_s: float = 30.0,
    poll_s: float = 0.4,
    deep_engine_factory: Callable[..., DeepAnalysis] = DeepAnalysis,
    public_fetch: Fetcher = http_get,
    web_fetch: PageFetcher = http_page,
) -> FastAPI:
    db_path, log_dir, frontend_dir = Path(db_path), Path(log_dir), Path(frontend_dir)
    deep_store = DeepStore(db_path.parent / DEEP_DB_PATH.name)  # junto a leads.db

    def open_db() -> LeadDatabase:
        # las quejas leídas en el análisis profundo alimentan el puntaje de prospección
        return LeadDatabase(db_path, pains=deep_store.pain_signals)

    runner = SearchRunner(db_path, Path(runs_dir), command_builder, stop_grace_s=stop_grace_s, poll_s=poll_s,
                          open_db=open_db)
    # el análisis del sector releva sus negocios con el mismo buscador, en una base aparte (junto a leads.db)
    deep_engine = deep_engine_factory(deep_store, sector_db=db_path.parent / "sector.db", runs_dir=Path(runs_dir),
                                      command_builder=command_builder)
    deep_runner = DeepRunner(deep_store, deep_engine)
    # datos públicos para cruzar con el panel del sector: se descargan una vez y se guardan junto a leads.db
    public = PublicContext(PublicCache(db_path.parent / "public", public_fetch))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if configure_logging:
            setup_logging(log_name="api.log")
        with open_db() as db:
            db.mark_stale_runs(status="stopped")  # búsquedas que quedaron "en curso" de un apagado anterior
        deep_store.mark_stale_runs()
        log.info("API lista · base: %s", db_path)
        try:
            yield
        finally:
            # con Ctrl+C el cierre llega cancelado: sin el finally, el análisis seguiría esperando el cupo de Groq y el
            # proceso no terminaría nunca. Primero el aviso de detener (inmediato), después esperar lo que haga falta.
            deep_runner.request_stop()
            try:
                await runner.shutdown()
                await asyncio.to_thread(deep_runner.shutdown)
            except asyncio.CancelledError:
                log.info("Cierre interrumpido: el análisis ya recibió el aviso de detenerse")

    app = FastAPI(title="Local Prospect Radar", version="1.3.1", lifespan=lifespan)
    app.state.runner = runner
    app.state.deep_runner = deep_runner
    app.state.open_db = open_db
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # servidor de desarrollo del front
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def require_run(db: LeadDatabase, run_id: int) -> dict:
        run = db.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"No existe la búsqueda #{run_id}")
        return run

    def search_out(run: dict) -> SearchOut:
        status, finished_at = run["status"], run["finished_at"]
        current = runner.active
        if current is not None and current.run_id == run["id"]:
            # Mientras el runner no dio el proceso por terminado, la búsqueda sigue "en curso": así
            # `status`, `/api/active` y `busy` nunca se contradicen (la base se cierra unos instantes antes).
            status, finished_at = "running", None
        return SearchOut(
            id=run["id"], status=status, started_at=run["started_at"], finished_at=finished_at,
            categories=run["categories"], zone=run["zone"], params=run["params"], label=run.get("label"),
            results_count=run["results_count"], no_web_count=run.get("no_web_count") or 0,
        )

    # ------------------------------------------------------------------ general

    @app.get("/api/health", tags=["general"])
    def health() -> dict:
        return {"status": "ok", "busy": runner.active is not None}

    @app.get("/api/config", tags=["general"])
    def config() -> dict:
        """Valores por defecto y listas que necesita el formulario de búsqueda."""
        return {
            "default_categories": list(DEFAULT_CATEGORIES),
            "defaults": {"limit": 50, "step_km": GRID_STEP_KM, "zoom": DEFAULT_ZOOM, "radius_km": 2.0},
            "limits": {"max_results": 5000, "max_radius_km": 50, "max_feed_results": MAX_FEED_RESULTS,
                       "min_step_km": 0.3, "max_step_km": 5},
            "website_labels": WEB_LABELS,
        }

    @app.get("/api/integrations", tags=["general"])
    def integrations() -> dict:
        """Qué servicios externos están configurados (nunca devuelve las claves), si Groq se quedó sin cupo
        diario (`quota`: hasta cuándo se espera el próximo intento; null si hay cupo) y cuánto queda (`budget`)."""
        return {
            "apify": {"configured": is_configured("APIFY_TOKEN")},
            "groq": {"configured": is_configured("GROQ_API_KEY"), "model": get_setting("GROQ_MODEL"), "quota": QUOTA.snapshot(),
                     # estimación propia de lo que queda del cupo diario (Groq no lo informa)
                     "budget": deep_engine.budget.available() if getattr(deep_engine, "budget", None) else None},
        }

    @app.get("/api/stats", response_model=StatsOut, tags=["prospectos"])
    def stats() -> dict:
        with open_db() as db:
            return db.stats()

    # ------------------------------------------------------------------ búsquedas

    @app.get("/api/active", tags=["búsquedas"])
    def active() -> dict:
        """Búsqueda en curso (para reengancharse tras recargar la página), o `null`."""
        run = runner.active
        if run is None:
            return {"active": None}
        with open_db() as db:
            info = db.get_run(run.run_id)
        return {"active": runner.snapshot(run), "search": search_out(info) if info else None}

    @app.post("/api/zone/preview", tags=["búsquedas"])
    def zone_preview(body: ZonePreviewIn) -> dict:
        """La zona que va a recorrer una búsqueda, para dibujarla antes de lanzarla: forma, puntos de
        búsqueda (la misma grilla que usa el scraper) y cuántas búsquedas de Maps implica."""
        zone = body.zone
        if zone.mode == "text":
            raise HTTPException(422, "La vista previa necesita una coordenada o un rectángulo")
        center, bbox = zone.center, zone.effective_bbox
        points = (grid_from_bbox(*bbox, step_km=body.step_km) if bbox
                  else grid_from_center(center.lat, center.lon, zone.radius_km, body.step_km))
        categories = normalize_categories(body.categories)
        return {
            "center": [center.lat, center.lon] if center else None,
            "shape": "square" if zone.is_square else "circle" if center else "bbox",
            "radius_km": zone.radius_km if center and not zone.is_square else None,
            "bbox": list(bbox) if bbox else None,
            "points": [[p.lat, p.lon] for p in points[:PREVIEW_MAX_POINTS]],
            "points_total": len(points),
            "categories": len(categories),
            "searches": len(points) * len(categories),
            "label": SearchIn(categories=body.categories, zone=zone, step_km=body.step_km).zone_label(),
        }

    @app.post("/api/searches", response_model=SearchOut, status_code=201, tags=["búsquedas"])
    async def start_search(body: SearchIn) -> SearchOut:
        if deep_runner.discovering:
            raise HTTPException(409, "El análisis del sector está relevando negocios en Maps (el buscador corre de a uno). Esperá a que termine o detenelo.")
        if runner.active is not None:
            raise HTTPException(409, f"Ya hay una búsqueda en curso (#{runner.active.run_id}). Detenela o esperá a que termine.")
        with open_db() as db:
            run_id = db.create_run(body.resolved_categories(), body.zone_label(), body.params())
        try:
            runner.start(run_id, body.to_cli_args(), body.limit)
        except Exception as exc:
            log.exception("No se pudo lanzar la búsqueda #%d", run_id)
            with open_db() as db:
                db.finish_run(run_id, "error")
            raise HTTPException(500, f"No se pudo iniciar la búsqueda: {exc}") from exc
        with open_db() as db:
            return search_out(require_run(db, run_id))

    @app.get("/api/searches", response_model=list[SearchOut], tags=["búsquedas"])
    def list_searches(limit: int = Query(100, ge=1, le=500)) -> list[SearchOut]:
        with open_db() as db:
            return [search_out(r) for r in db.list_runs(limit)]

    @app.get("/api/searches/{run_id}", response_model=SearchOut, tags=["búsquedas"])
    def get_search(run_id: int) -> SearchOut:
        with open_db() as db:
            return search_out(require_run(db, run_id))

    @app.patch("/api/searches/{run_id}", response_model=SearchOut, tags=["búsquedas"])
    def rename_search(run_id: int, body: SearchLabelIn) -> SearchOut:
        """Le pone un nombre a la búsqueda (para encontrarla en el historial). Vacío = vuelve a mostrar la zona."""
        with open_db() as db:
            if not db.set_run_label(run_id, body.label):
                raise HTTPException(404, f"No existe la búsqueda #{run_id}")
            return search_out(require_run(db, run_id))

    @app.post("/api/searches/{run_id}/stop", tags=["búsquedas"], status_code=202)
    def stop_search(run_id: int) -> dict:
        """Detención ordenada: se conserva todo lo encontrado hasta ese momento."""
        if not runner.request_stop(run_id):
            raise HTTPException(409, f"La búsqueda #{run_id} no está en curso")
        return {"stopping": True, "run_id": run_id}

    @app.delete("/api/searches/{run_id}", status_code=204, tags=["búsquedas"])
    def delete_search(run_id: int) -> Response:
        """Borra la búsqueda y sus resultados del historial. No toca Mis prospectos."""
        if runner.active is not None and runner.active.run_id == run_id:
            raise HTTPException(409, "No se puede borrar una búsqueda en curso. Detenela primero.")
        with open_db() as db:
            require_run(db, run_id)
            db.delete_run(run_id)
        return Response(status_code=204)

    @app.get("/api/searches/{run_id}/events", tags=["búsquedas"])
    async def search_events(run_id: int, request: Request) -> StreamingResponse:
        """Progreso en vivo (Server-Sent Events).

        Eventos: `snapshot` (estado completo al conectar), `progress`, `activity`, `result` (negocio
        completo, el mismo formato que `/results`) y `done`. Si la búsqueda ya terminó, se envía
        `snapshot` con `finished: true` y `done`, y se cierra.
        """
        with open_db() as db:
            run = require_run(db, run_id)

        async def stream() -> AsyncIterator[str]:
            current = runner.active
            if current is None or current.run_id != run_id:
                final = {"run_id": run_id, "status": run["status"], "results": run["results_count"]}
                yield _sse("snapshot", {**final, "finished": True, "activity": []})
                yield _sse("done", {**final, "stopped": run["status"] == "stopped"})
                return
            q = current.subscribe()  # primero suscribirse y después tomar la foto: no se pierde nada
            try:
                yield _sse("snapshot", runner.full_snapshot(current))
                while True:
                    try:
                        event, data = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        if await request.is_disconnected():
                            return
                        yield ": keepalive\n\n"
                        continue
                    yield _sse(event, data)
                    if event == "done":
                        return
            finally:
                current.unsubscribe(q)

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/searches/{run_id}/results", response_model=list[LeadOut], tags=["búsquedas"])
    def search_results(
        run_id: int,
        min_score: int = Query(0, ge=0, le=100),
        only_no_web: bool = False,
        category: Optional[str] = None,
        saved: Optional[bool] = None,
        min_negative_ratio: Optional[float] = Query(
            None, ge=0, le=1, description="Solo negocios cuyo ratio de reseñas de 1-2 estrellas llegue a este valor."
        ),
    ) -> list[dict]:
        with open_db() as db:
            require_run(db, run_id)
            rows = db.run_results(run_id)
        return _filter_rows(rows, min_score, only_no_web, category, saved, min_negative_ratio)

    @app.post("/api/searches/{run_id}/save", response_model=SavedOut, tags=["búsquedas"])
    def save_results(run_id: int, body: SaveIn) -> SavedOut:
        """Copia los resultados elegidos a una lista de Mis prospectos (sin lista = la primera). Los que ya estaban
        en otra lista no se mudan salvo `move_existing`: vuelven en `elsewhere` para preguntar."""
        with open_db() as db:
            require_run(db, run_id)
            try:
                report = db.save_results_report(run_id, body.ids, body.list_id, body.move_existing)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        log.info("Guardados %d resultados de la búsqueda #%d en la lista %s", report["saved"], run_id, report["list_id"])
        return SavedOut(saved=report["saved"], list_id=report["list_id"], new=len(report["new"]),
                        moved=len(report["moved"]), elsewhere=report["elsewhere"])

    @app.get("/api/searches/{run_id}/export", tags=["búsquedas"])
    def export_results(
        run_id: int,
        format: Literal["xlsx", "csv"] = "xlsx",
        ids: Optional[str] = Query(None, description="IDs separados por coma; vacío = todos."),
        min_score: int = Query(0, ge=0, le=100),
        only_no_web: bool = False,
        category: Optional[str] = None,
    ) -> Response:
        with open_db() as db:
            require_run(db, run_id)
            rows = db.run_results(run_id)
        rows = _filter_rows(rows, min_score, only_no_web, category, None)
        if ids:
            wanted = {i for i in ids.split(",") if i}
            rows = [r for r in rows if r["id"] in wanted]
        return _download(leads_to_bytes(rows, format), format, f"busqueda_{run_id}")

    # ------------------------------------------------------------------ sector

    @app.get("/api/sector", tags=["sector"])
    def sector_basic(
        run_ids: str = Query(..., description="IDs de búsquedas separados por coma (se unen sin repetir negocios)."),
        category: Optional[str] = None,
        high_complaint: float = Query(0.25, ge=0, le=1, description="Desde qué ratio de quejas es 'muy quejado'."),
        min_reviews: int = Query(30, ge=1, description="Mínimo de reseñas para considerar el ratio confiable."),
    ) -> dict:
        """Análisis básico del sector: digitalización, reputación, rubros y temas. Sin costo ni IA."""
        try:
            ids = list(dict.fromkeys(int(x) for x in run_ids.split(",") if x.strip()))
        except ValueError:
            raise HTTPException(422, "run_ids debe ser una lista de números separados por coma")
        if not ids:
            raise HTTPException(422, "Indicá al menos una búsqueda")
        with open_db() as db:
            runs, data = load_sector_rows(db, ids, category)  # un negocio en varias búsquedas cuenta una vez
        return {
            "runs": runs, "category": category,
            "analysis": analyze_sector(data, high_complaint=high_complaint, min_reviews=min_reviews),
        }

    register_deep_routes(app, deep_runner, scraper_busy=lambda: runner.active is not None, lead_sources=[db_path],
                         open_leads=open_db, public=public)

    # ------------------------------------------------------------------ prospectos

    @app.post("/api/prospects/import", response_model=LeadOut, status_code=201, tags=["prospectos"])
    async def import_prospect(body: ImportPlaceIn) -> dict:
        """Agrega un negocio puntual a Mis prospectos a partir del link de su ficha de Maps, sin pasar por
        una búsqueda: para el que identificás vos por fuera del radar. Si ya estaba guardado, actualiza
        sus datos (sin tocar su estado ni sus notas)."""
        if runner.active is not None or deep_runner.busy:
            raise HTTPException(409, "Hay una búsqueda o un análisis del sector en curso. Esperá a que termine.")
        if body.list_id is not None:
            with open_db() as db:
                if db.get_list(body.list_id) is None:
                    raise HTTPException(422, "No existe esa lista")
        try:
            result = await run_import(import_command_builder(body.url, db_path, body.list_id), timeout_s=import_timeout_s)
        except PlaceImportError as exc:
            raise HTTPException(422, str(exc)) from exc
        with open_db() as db:
            if body.move_existing and body.list_id is not None:
                db.move_to_list([result["id"]], body.list_id)
            prospect = db.get_prospect(result["id"])
        if prospect is None:
            raise HTTPException(500, "Se agregó pero no se pudo leer de nuevo. Revisá Mis prospectos.")
        return prospect

    @app.get("/api/prospects", response_model=list[LeadOut], tags=["prospectos"])
    def list_prospects(
        min_score: int = Query(0, ge=0, le=100),
        only_no_web: bool = False,
        category: Optional[str] = None,
        limit: Optional[int] = Query(None, ge=1),
        list_id: Optional[int] = Query(None, description="Solo los de esta lista."),
    ) -> list[dict]:
        with open_db() as db:
            return db.query_leads(min_score=min_score, no_website_only=only_no_web, category=category, limit=limit,
                                  list_id=list_id)

    @app.post("/api/prospects/move", tags=["prospectos"])
    def move_prospects(body: MoveIn) -> dict:
        """Pasa prospectos a otra lista con todo lo suyo (estado, notas, seguimiento); queda en su historial."""
        with open_db() as db:
            try:
                return {"moved": db.move_to_list(body.ids, body.list_id)}
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    # ------------------------------------------------------------------ listas (solapas de Mis prospectos)

    @app.get("/api/prospect-lists", response_model=list[ProspectListOut], tags=["prospectos"])
    def prospect_lists() -> list[dict]:
        """Las listas de Mis prospectos, en orden, con cuántos tiene cada una."""
        with open_db() as db:
            return db.lists()

    @app.post("/api/prospect-lists", response_model=ProspectListOut, status_code=201, tags=["prospectos"])
    def create_prospect_list(body: ProspectListIn) -> dict:
        with open_db() as db:
            try:
                return db.create_list(body.name, body.description)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    @app.patch("/api/prospect-lists/{list_id}", response_model=ProspectListOut, tags=["prospectos"])
    def update_prospect_list(list_id: int, body: ProspectListUpdateIn) -> dict:
        with open_db() as db:
            try:
                updated = db.update_list(list_id, name=body.name, description=body.description)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if updated is None:
            raise HTTPException(404, "No existe esa lista")
        return updated

    @app.delete("/api/prospect-lists/{list_id}", response_model=ListDeletedOut, tags=["prospectos"])
    def delete_prospect_list(list_id: int, move_to: Optional[int] = None, delete_prospects: bool = False) -> dict:
        """Borra una lista. Si tiene prospectos: `move_to` (a qué lista pasan) o `delete_prospects=true` (se borran
        con ella, irreversible). La única lista que queda no se puede borrar."""
        with open_db() as db:
            try:
                return db.delete_list(list_id, move_to=move_to, delete_prospects=delete_prospects)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    # ------------------------------------------------------------------ mensajes guardados de cada lista

    def _template_call(list_id: int, action: Callable[[LeadDatabase], object]) -> dict:
        with open_db() as db:
            try:
                action(db)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return db.get_list(list_id)

    @app.post("/api/prospect-lists/{list_id}/templates", response_model=ProspectListOut, status_code=201,
              tags=["prospectos"])
    def create_template(list_id: int, body: TemplateIn) -> dict:
        """Guarda un mensaje en la lista (al final). Devuelve la lista con sus mensajes."""
        return _template_call(list_id, lambda db: db.create_template(list_id, body.name, body.body, body.channel, body.subject))

    @app.put("/api/prospect-lists/{list_id}/templates/order", response_model=ProspectListOut, tags=["prospectos"])
    def reorder_templates(list_id: int, body: TemplateOrderIn) -> dict:
        return _template_call(list_id, lambda db: db.reorder_templates(list_id, body.ids))

    @app.post("/api/prospect-lists/{list_id}/templates/copy", response_model=TemplatesCopiedOut, tags=["prospectos"])
    def copy_templates(list_id: int, body: TemplateCopyIn) -> dict:
        """Copia mensajes de otra lista (todos o los elegidos). Los que ya están iguales se saltean."""
        result: dict = {}
        current = _template_call(list_id, lambda db: result.update(db.copy_templates(list_id, body.from_list_id, body.ids)))
        return {**result, "list": current}

    @app.patch("/api/prospect-lists/{list_id}/templates/{template_id}", response_model=ProspectListOut, tags=["prospectos"])
    def update_template(list_id: int, template_id: int, body: TemplateUpdateIn) -> dict:
        return _template_call(list_id, lambda db: db.update_template(
            list_id, template_id, name=body.name, channel=body.channel, subject=body.subject, body=body.body))

    @app.delete("/api/prospect-lists/{list_id}/templates/{template_id}", response_model=ProspectListOut, tags=["prospectos"])
    def delete_template(list_id: int, template_id: int) -> dict:
        return _template_call(list_id, lambda db: db.delete_template(list_id, template_id))

    # ------------------------------------------------------------------ columnas del tablero de cada lista

    @app.post("/api/prospect-lists/{list_id}/stages", response_model=ProspectListOut, status_code=201,
              tags=["prospectos"])
    def create_stage(list_id: int, body: StageIn) -> dict:
        """Agrega una columna al final del tablero de la lista. Devuelve la lista con sus columnas."""
        with open_db() as db:
            try:
                db.create_stage(list_id, body.label, color=body.color, open_=body.open)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return db.get_list(list_id)

    @app.put("/api/prospect-lists/{list_id}/stages/order", response_model=ProspectListOut, tags=["prospectos"])
    def reorder_stages(list_id: int, body: StageOrderIn) -> dict:
        """Ordena las columnas: se mandan todas, en el orden nuevo. Nadie cambia de columna."""
        with open_db() as db:
            try:
                db.reorder_stages(list_id, body.ids)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return db.get_list(list_id)

    @app.patch("/api/prospect-lists/{list_id}/stages/{stage_id}", response_model=ProspectListOut, tags=["prospectos"])
    def update_stage(list_id: int, stage_id: int, body: StageUpdateIn) -> dict:
        """Renombra, cambia el color o marca abierta / cerrada una columna (lo que venga)."""
        with open_db() as db:
            try:
                db.update_stage(list_id, stage_id, label=body.label, color=body.color, open_=body.open)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            return db.get_list(list_id)

    @app.delete("/api/prospect-lists/{list_id}/stages/{stage_id}", response_model=StageDeletedOut,
                tags=["prospectos"])
    def delete_stage(list_id: int, stage_id: int,
                     move_to: Optional[int] = Query(None, description="Columna de la lista a la que pasan sus prospectos.")) -> dict:
        """Borra una columna. Si tiene prospectos hay que decir a qué columna pasan (queda en su historial).
        La de entrada no se borra."""
        with open_db() as db:
            try:
                return db.delete_stage(list_id, stage_id, move_to=move_to)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    @app.patch("/api/prospects/{lead_id}", response_model=LeadOut, tags=["prospectos"])
    def update_prospect(lead_id: str, body: ProspectUpdateIn) -> dict:
        """Mueve el prospecto de columna en el tablero (y, si viene `note`, la suma al historial de notas)."""
        with open_db() as db:
            try:
                found = db.update_prospect(lead_id, status=body.status, note=body.note)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if not found:
                raise HTTPException(404, "Ese negocio no está en Mis prospectos")
            if "instagram" in body.model_fields_set:  # cambia el puntaje de propensión
                db.set_instagram(lead_id, body.instagram)
            meta = {k: getattr(body, k) for k in ("priority", "tags", "next_contact") if k in body.model_fields_set}
            if meta:
                try:
                    db.set_meta(lead_id, **meta)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            return db.get_prospect(lead_id)

    @app.get("/api/prospects/follow-ups", response_model=FollowUpsOut, tags=["prospectos"])
    def prospect_follow_ups() -> dict:
        """Prospectos que piden seguimiento hoy: llegó la fecha de volver a contactarlos, o pasaron más de 48 h
        sin novedades. Lo consulta el menú cada tanto para mostrar el aviso."""
        with open_db() as db:
            items = db.follow_ups()
        due = sum(1 for i in items if i["follow_up"]["kind"] == "due")
        return {"count": len(items), "due": due, "stale": len(items) - due, "items": items}

    # ------------------------------------------------------------------ contactos del prospecto

    @app.get("/api/prospects/{lead_id}/contacts", response_model=list[ContactOut], tags=["prospectos"])
    def prospect_contacts(lead_id: str) -> list[dict]:
        """Mails, teléfonos, WhatsApp y redes del prospecto, además del teléfono que trajo Maps."""
        with open_db() as db:
            try:
                return db.contacts(lead_id)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc

    @app.post("/api/prospects/{lead_id}/contacts", response_model=ContactOut, status_code=201, tags=["prospectos"])
    def add_prospect_contact(lead_id: str, body: ContactIn) -> dict:
        with open_db() as db:
            try:
                contact, status = db.add_contact(lead_id, body.kind, body.value, body.label)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if status == "exists":
            raise HTTPException(422, "Ese contacto ya está cargado")
        return contact

    @app.delete("/api/prospects/{lead_id}/contacts/{contact_id}", response_model=RemovedOut, tags=["prospectos"])
    def delete_prospect_contact(lead_id: str, contact_id: int) -> dict:
        with open_db() as db:
            if not db.delete_contact(lead_id, contact_id):
                raise HTTPException(404, "No existe ese contacto")
        return {"removed": 1}

    @app.post("/api/prospects/{lead_id}/contacts/parse", response_model=list[ContactParsedOut], tags=["prospectos"])
    def parse_prospect_contacts(lead_id: str, body: ContactParseIn) -> list[dict]:
        """Lee un texto pegado y devuelve los contactos que encuentra, marcando los que ya están cargados. No guarda
        nada: el usuario elige cuáles sumar con `contacts/import`."""
        with open_db() as db:
            try:
                db._require_lead(lead_id)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            known = db.known_contact_keys(lead_id)
            phone = (db.get_prospect(lead_id) or {}).get("phone")
        out = []
        for c in extract_contacts(body.text, known_phone=phone):
            out.append({**c, "exists": clean_contact(c["kind"], c["value"])[1] in known})
        return out

    @app.post("/api/prospects/{lead_id}/contacts/import", response_model=ContactsImportOut, tags=["prospectos"])
    def import_prospect_contacts(lead_id: str, body: ContactsImportIn) -> dict:
        """Suma los contactos elegidos (los que ya estaban se saltean)."""
        with open_db() as db:
            try:
                result = db.add_contacts(lead_id, [i.model_dump() for i in body.items], source=body.source)
                return {**result, "contacts": db.contacts(lead_id)}
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc

    @app.post("/api/prospects/{lead_id}/contacts/from-web", response_model=WebContactsOut, tags=["prospectos"])
    def prospect_contacts_from_web(lead_id: str, body: WebContactsIn) -> dict:
        """Lee su sitio web (inicio y hasta 3 páginas de contacto, respetando su robots.txt) y devuelve los mails,
        teléfonos de enlaces, WhatsApp y redes que encuentra, marcando los que ya están. No guarda nada: los
        elegidos se suman con `contacts/import` y `source: web`."""
        with open_db() as db:
            prospect = db.get_prospect(lead_id)
            if prospect is None:
                raise HTTPException(404, "Ese negocio no está en Mis prospectos")
            known = db.known_contact_keys(lead_id)
        url = (body.url or "").strip() or site_of(prospect)
        if not url:
            raise HTTPException(422, "No tiene un sitio web propio cargado")
        try:
            result = find_site_contacts(url, web_fetch)
        except SiteError as exc:
            raise HTTPException(422, str(exc)) from exc
        contacts = [{**c, "exists": clean_contact(c["kind"], c["value"])[1] in known} for c in result["contacts"]]
        return {**result, "contacts": contacts}

    @app.get("/api/prospects/{lead_id}/notes", response_model=list[NoteOut], tags=["prospectos"])
    def prospect_notes(lead_id: str) -> list[dict]:
        """Las notas del prospecto, de la más nueva a la más vieja, con su fecha (y la de edición, si se corrigió)."""
        with open_db() as db:
            if db.get_prospect(lead_id) is None:
                raise HTTPException(404, "Ese negocio no está en Mis prospectos")
            return db.notes(lead_id)

    @app.post("/api/prospects/{lead_id}/notes", response_model=NoteOut, status_code=201, tags=["prospectos"])
    def add_prospect_note(lead_id: str, body: NoteIn) -> dict:
        """Suma una nota al historial del prospecto, con la fecha de hoy."""
        with open_db() as db:
            note = db.add_note(lead_id, body.text)
        if note is None:
            raise HTTPException(404, "Ese negocio no está en Mis prospectos")
        return note

    @app.patch("/api/prospects/{lead_id}/notes/{note_id}", response_model=NoteOut, tags=["prospectos"])
    def edit_prospect_note(lead_id: str, note_id: int, body: NoteIn) -> dict:
        """Corrige una nota: conserva cuándo se escribió y registra cuándo se editó."""
        with open_db() as db:
            note = db.edit_note(lead_id, note_id, body.text)
        if note is None:
            raise HTTPException(404, "No existe esa nota")
        return note

    @app.get("/api/prospects/{lead_id}/events", response_model=list[ProspectEventOut], tags=["prospectos"])
    def prospect_events(lead_id: str) -> list[dict]:
        """Historial del prospecto: cuándo se guardó y cada cambio de estado."""
        with open_db() as db:
            if db.get_prospect(lead_id) is None:
                raise HTTPException(404, "Ese negocio no está en Mis prospectos")
            return db.prospect_events(lead_id)

    @app.post("/api/prospects/remove", response_model=RemovedOut, tags=["prospectos"])
    def remove_prospects(body: IdsIn) -> RemovedOut:
        """Quita prospectos de la lista. Siguen disponibles en el historial de búsquedas."""
        with open_db() as db:
            before = len(db.saved_ids())
            db.delete_leads(body.ids)
            removed = before - len(db.saved_ids())
        log.info("Quitados %d prospectos", removed)
        return RemovedOut(removed=removed)

    @app.get("/api/prospects/export", tags=["prospectos"])
    def export_prospects(
        format: Literal["xlsx", "csv"] = "xlsx",
        min_score: int = Query(0, ge=0, le=100),
        only_no_web: bool = False,
        category: Optional[str] = None,
        list_id: Optional[int] = None,
    ) -> Response:
        with open_db() as db:
            rows = db.query_leads(min_score=min_score, no_website_only=only_no_web, category=category, list_id=list_id)
        return _download(leads_to_bytes(rows, format), format, "prospectos")

    # va después de /export y /follow-ups: si no, "export" se tomaría como un id
    @app.get("/api/prospects/{lead_id}", response_model=LeadOut, tags=["prospectos"])
    def get_prospect(lead_id: str) -> dict:
        """Un prospecto con todo lo de la tarjeta (estado, última nota, prioridad, tags, aviso de seguimiento)."""
        with open_db() as db:
            prospect = db.get_prospect(lead_id)
        if prospect is None:
            raise HTTPException(404, "Ese negocio no está en Mis prospectos")
        return prospect

    # ------------------------------------------------------------------ logs

    @app.get("/api/logs", response_model=list[LogFileOut], tags=["logs"])
    def list_logs() -> list[LogFileOut]:
        if not log_dir.exists():
            return []
        return [
            LogFileOut(
                name=p.relative_to(log_dir).as_posix(), size=p.stat().st_size,
                modified=datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            )
            for p in _log_files(log_dir)
        ]

    @app.get("/api/logs/tail", response_model=LogTailOut, tags=["logs"])
    def tail_log(
        name: str = Query(..., description="Nombre tal como lo devuelve /api/logs"),
        lines: int = Query(300, ge=1, le=5000),
        only_problems: bool = False,
    ) -> LogTailOut:
        path = (log_dir / name).resolve()
        if log_dir.resolve() not in path.parents or not path.is_file():  # nada de salir de la carpeta de logs
            raise HTTPException(404, "Archivo de log no encontrado")
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = content
        if only_problems:
            selected, in_trace = [], False
            for line in content:
                if PROBLEM_RE.search(line):
                    selected.append(line)
                    in_trace = True
                elif in_trace and not LOG_LINE_START_RE.match(line):  # el traceback que sigue a un ERROR
                    selected.append(line)
                else:
                    in_trace = False
        return LogTailOut(name=name, total=len(content), lines=selected[-lines:])

    # ------------------------------------------------------------------ front

    if (frontend_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
    else:
        @app.get("/", response_class=HTMLResponse, include_in_schema=False)
        def home() -> str:
            return ("<body style='font-family:sans-serif;padding:2rem'><h2>Local Prospect Radar · API</h2>"
                    "<p>La API está funcionando. Documentación interactiva: <a href='/docs'>/docs</a></p></body>")

    return app
