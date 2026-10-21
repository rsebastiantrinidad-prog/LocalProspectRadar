"""Análisis profundo del sector por API: estimar, confirmar el gasto, seguir el progreso y leer el informe.

Es independiente de "Buscar negocios": se pide un rubro y una zona, y el análisis releva sus propios
negocios en Maps. Corre un análisis por vez en un hilo propio (el cupo de tokens de Groq es uno solo).
El progreso queda en la base: el front lo consulta con GET.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from gmaps_scraper.core.grid import parse_coordinate
from gmaps_scraper.deep.aggregate import problem_detail
from gmaps_scraper.deep.dashboard import dashboard_data, evidence, latest_results
from gmaps_scraper.deep.merge import apply_groups
from gmaps_scraper.deep.pipeline import DeepAnalysis, DeepParams, SectorRequest, estimate_sector, sector_key
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.deep.taxonomy import PROMPT_VERSION
from gmaps_scraper.public.context import SOURCES as PUBLIC_SOURCES, PublicContext
from gmaps_scraper.settings import is_configured
from gmaps_scraper.storage.database import LeadDatabase

log = logging.getLogger(__name__)


class DeepIn(BaseModel):
    category: str = Field(..., min_length=2, max_length=80, description="Rubro a analizar (uno).")
    coord: str = Field(..., description="Centro de la zona, pegado desde Google Maps.")
    radius_km: float = Field(3.0, ge=0.5, le=30)
    discover_limit: int = Field(60, ge=5, le=300, description="Negocios a relevar en Maps (gratis).")
    max_businesses: int = Field(25, ge=1, le=100, description="De esos, los más quejados que se analizan.")
    reviews_per_business: int = Field(30, ge=5, le=200, description="Tope de reseñas negativas por negocio.")
    max_stars: int = Field(3, ge=1, le=3, description="Qué cuenta como reseña negativa: de 1 a este número de estrellas.")
    min_negatives: int = Field(3, ge=1)

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        return " ".join(v.lower().split())

    @field_validator("coord")
    @classmethod
    def _coord(cls, v: str) -> str:
        parse_coordinate(v)  # mensaje claro si no se reconoce
        return v

    def request(self) -> SectorRequest:
        c = parse_coordinate(self.coord)
        return SectorRequest(self.category, c.lat, c.lon, self.radius_km, self.discover_limit,
                             DeepParams(self.max_businesses, self.reviews_per_business, self.max_stars, self.min_negatives))


class EvidenceIn(BaseModel):
    lead_ids: list[str] = Field(..., min_length=1, max_length=5000, description="Negocios del cruce actual del panel.")
    theme: Optional[str] = None
    problem: Optional[str] = None
    since: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}$", description="Desde este mes (AAAA-MM).")
    max_stars: int = Field(3, ge=1, le=3)


class SectorProspectsIn(BaseModel):
    lead_ids: list[str] = Field(..., min_length=1, max_length=500, description="Negocios del panel a guardar.")
    list_id: Optional[int] = Field(None, description="Lista de Mis prospectos. Vacío = la primera.")
    move_existing: bool = Field(False, description="Los que ya estaban en otra lista, mudarlos a esta.")


class ContextSectorIn(BaseModel):
    sector: str = Field(..., min_length=1, max_length=80)
    lat: Optional[float] = Field(None, ge=-90, le=90, description="Centro de los negocios del rubro.")
    lon: Optional[float] = Field(None, ge=-180, le=180)


class ContextIn(BaseModel):
    sources: list[Literal["precios", "mercado"]] = Field(..., min_length=1)
    sectors: list[ContextSectorIn] = Field(..., min_length=1, max_length=30)


class DeepStartIn(DeepIn):
    max_cost_usd: float = Field(..., gt=0, le=50, description="Gasto máximo en Apify que confirmó el usuario.")


def load_sector_rows(db: LeadDatabase, run_ids: list[int], category: Optional[str]) -> tuple[list[dict], list[dict]]:
    """Negocios de varias búsquedas (cada uno una vez), opcionalmente de un rubro. Devuelve (búsquedas, filas).
    Lo usa el análisis básico del sector."""
    rows: dict[str, dict] = {}
    runs = []
    for run_id in dict.fromkeys(run_ids):
        run = db.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"No existe la búsqueda #{run_id}")
        runs.append({"id": run["id"], "zone": run["zone"], "categories": run["categories"], "results_count": run["results_count"]})
        for r in db.run_results(run_id):
            rows.setdefault(r["id"], r)
    data = list(rows.values())
    if category:
        data = [r for r in data if r["query_category"].lower() == category.lower()]
    return runs, data


class DeepRunner:
    def __init__(self, store: DeepStore, engine: DeepAnalysis) -> None:
        self.store, self.engine = store, engine
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._skip = threading.Event()  # pasar al informe con lo ya clasificado, sin esperar el cupo de Groq
        self.active_id: Optional[int] = None

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def discovering(self) -> bool:
        """El análisis está usando el buscador de Maps (no puede correr a la vez que una búsqueda)."""
        return self.busy and self.engine.discovering

    def start(self, request: SectorRequest, max_cost_usd: float, params: dict) -> int:
        with self._lock:
            if self.busy:
                raise HTTPException(409, f"Ya hay un análisis del sector en curso (#{self.active_id})")
            run_id = self.store.create_run({**params, "sector": request.category, "max_cost_usd": max_cost_usd,
                                            "lat": request.lat, "lon": request.lon, "lead_ids": []})
            self._stop.clear()
            self._skip.clear()
            self.active_id = run_id
            self.engine.discovering = True  # desde ya: no se puede lanzar una búsqueda en el medio
            self._thread = threading.Thread(target=self._work, args=(run_id, request, max_cost_usd), daemon=True,
                                            name=f"deep-{run_id}")
            self._thread.start()
            return run_id

    def resume(self, run_id: int) -> None:
        """Retoma un análisis detenido, interrumpido o con error, desde donde quedó."""
        with self._lock:
            if self.busy:
                raise HTTPException(409, f"Ya hay un análisis del sector en curso (#{self.active_id})")
            run = self.store.get_run(run_id)
            if run is None:
                raise HTTPException(404, f"No existe el análisis profundo #{run_id}")
            if run["status"] == "done":
                raise HTTPException(409, f"El análisis #{run_id} ya terminó")
            if not (run["params"] or {}).get("lead_ids"):
                raise HTTPException(409, "Este análisis se interrumpió antes de elegir los negocios: volvé a estimar y empezarlo de nuevo")
            self.store.update_run(run_id, status="running", finished_at=None, error=None)
            self._stop.clear()
            self._skip.clear()
            self.active_id = run_id
            self._thread = threading.Thread(target=self._work, args=(run_id, None, 0.0), daemon=True, name=f"deep-{run_id}")
            self._thread.start()

    def _work(self, run_id: int, request: Optional[SectorRequest], max_cost_usd: float) -> None:
        try:
            if request is None:  # reanudación
                report = self.engine.resume_sector(run_id, should_stop=self._stop.is_set, should_skip=self._skip.is_set)
            else:
                report = self.engine.run_sector(run_id, request, max_cost_usd, should_stop=self._stop.is_set,
                                                should_skip=self._skip.is_set)
            run = self.store.get_run(run_id) or {}
            progress = {**(run.get("progress") or {}), "stage": "done"}
            done = report.get("run", {})
            partial = self._stop.is_set() or bool(done.get("skipped_classification") or done.get("merge_pending"))
            self.store.finish_run(run_id, "stopped" if partial else "done", report=report, progress=progress)
        except Exception as exc:  # noqa: BLE001 - cualquier falla queda registrada en la corrida
            log.exception("Análisis del sector #%d falló", run_id)
            self.store.finish_run(run_id, "error", error=str(exc))
        finally:
            self.engine.discovering = False
            self.active_id = None

    def skip(self, run_id: int) -> None:
        """Corta la espera de cupo y pasa al informe con lo ya clasificado (lo pendiente queda para reanudar)."""
        run = self.store.get_run(run_id)
        if self.active_id != run_id or not self.busy or run is None or run["status"] != "running":
            raise HTTPException(409, f"El análisis #{run_id} no está en curso")
        if ((run.get("progress") or {}).get("stage")) != "classify":
            raise HTTPException(409, "Solo se puede pasar al informe durante la detección de problemas")
        self._skip.set()

    def stop(self, run_id: int) -> bool:
        if self.active_id != run_id:
            return False
        self._stop.set()
        return True

    def request_stop(self) -> None:
        """Avisa al análisis en curso que se detenga (no espera). Corta también una espera larga de cupo."""
        self._stop.set()

    def shutdown(self, wait_s: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(wait_s)


def register_deep_routes(app: FastAPI, runner: DeepRunner, scraper_busy: Callable[[], bool], lead_sources: list[Path],
                         open_leads: Callable[[], LeadDatabase], public: PublicContext) -> None:
    store, engine = runner.store, runner.engine
    sources = [engine.sector_db, *lead_sources]  # de dónde sale lo que sabemos de cada negocio (web, rating, teléfono)

    def integrations() -> dict:
        return {"apify": is_configured("APIFY_TOKEN"), "groq": is_configured("GROQ_API_KEY")}

    def require(run_id: int) -> dict:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(404, f"No existe el análisis profundo #{run_id}")
        if run["status"] == "running" and runner.active_id != run_id:
            run["status"] = "stopped"  # quedó "en curso" de un apagado anterior
        return run

    @app.get("/api/sector/dashboard", tags=["sector"])
    def sector_dashboard() -> dict:
        """Todo lo capturado en los análisis del sector, junto, para el panel: negocios (con su presencia web
        y reputación) y cada reseña negativa analizada con sus problemas. El front filtra y cruza."""
        with open_leads() as db:
            saved = db.saved_ids()
        return dashboard_data(store, sources, saved)

    @app.post("/api/sector/prospects", tags=["sector"])
    def sector_prospects(body: SectorProspectsIn) -> dict:
        """Lleva negocios del panel a Mis prospectos, con lo que vio el buscador de Maps (web, teléfono, rating).
        Los nuevos arrancan "pendiente"; los que ya estaban no pierden su estado."""
        ids = list(dict.fromkeys(body.lead_ids))
        rows = latest_results(sources, ids)
        sector_of = {b["lead_id"]: b["sector"] for b in store.businesses(ids)}
        by_sector: dict[str, list[dict]] = {}
        for lead_id, row in rows.items():
            by_sector.setdefault(sector_of.get(lead_id) or row.get("query_category") or "", []).append(row)
        moved: list[str] = []
        elsewhere: list[dict] = []
        with open_leads() as db:
            if body.list_id is not None and db.get_list(body.list_id) is None:
                raise HTTPException(422, "No existe esa lista")
            before = db.saved_ids()
            for sector, group in by_sector.items():
                report = db.save_to_list(
                    group, f"Guardado desde el análisis del sector ({sector})" if sector else "Guardado desde el análisis del sector",
                    body.list_id, body.move_existing)
                moved += report["moved"]
                elsewhere += report["elsewhere"]
                target = report["list_id"]
        return {"saved": len(rows), "new": sum(1 for i in rows if i not in before),
                "missing": [i for i in ids if i not in rows], "list_id": target if rows else body.list_id,
                "moved": len(moved), "elsewhere": elsewhere}

    @app.post("/api/sector/context", tags=["sector"])
    def sector_context(body: ContextIn) -> dict:
        """Datos públicos del rubro y su zona para cruzar con las reseñas: precios (IPC del INDEC) y mercado
        (establecimientos del CEP XXI). La primera vez descarga los archivos (unos 10 MB); después usa la copia."""
        wanted = set(body.sources)
        return {"sources": {k: PUBLIC_SOURCES[k] for k in body.sources},
                "sectors": [public.sector(s.sector, s.lat, s.lon, wanted) for s in body.sectors]}

    @app.post("/api/sector/evidence", tags=["sector"])
    def sector_evidence(body: EvidenceIn) -> dict:
        """Citas textuales que respaldan un cruce del panel."""
        return {"quotes": evidence(store, body.lead_ids, body.theme, body.problem, body.since, body.max_stars)}

    @app.post("/api/sector/deep/estimate", tags=["sector"])
    def deep_estimate(body: DeepIn) -> dict:
        """Topes de costo y tiempo antes de empezar. No gasta nada."""
        return {**estimate_sector(body.request(), engine.tpm, engine.budget), "integrations": integrations(),
                "busy": {"search": scraper_busy(), "deep": runner.active_id}}

    @app.post("/api/sector/deep", status_code=202, tags=["sector"])
    def deep_start(body: DeepStartIn) -> dict:
        """Releva los negocios del rubro en la zona y los analiza, sin pasarse del gasto máximo confirmado."""
        missing = [name for name, ok in (("APIFY_TOKEN", integrations()["apify"]), ("GROQ_API_KEY", integrations()["groq"])) if not ok]
        if missing:
            raise HTTPException(503, f"Falta configurar {' y '.join(missing)} en .env")
        if scraper_busy():
            raise HTTPException(409, "Hay una búsqueda de negocios en curso: el buscador de Maps corre de a uno. Esperá a que termine o detenela.")
        run_id = runner.start(body.request(), body.max_cost_usd, body.model_dump(exclude={"max_cost_usd"}))
        return require(run_id)

    @app.get("/api/sector/deep", tags=["sector"])
    def deep_list(limit: int = Query(50, ge=1, le=500)) -> list[dict]:
        runs = store.list_runs(limit)
        for r in runs:
            if r["status"] == "running" and runner.active_id != r["id"]:
                r["status"] = "stopped"
        return runs

    @app.get("/api/sector/deep/{run_id}", tags=["sector"])
    def deep_get(run_id: int) -> dict:
        """La corrida con su progreso y, al terminar, el informe."""
        return require(run_id)

    @app.post("/api/sector/deep/{run_id}/resume", status_code=202, tags=["sector"])
    def deep_resume(run_id: int) -> dict:
        """Retoma un análisis detenido o interrumpido: mismos negocios, sin volver a relevar en Maps; solo baja las
        reseñas que falten y clasifica las pendientes (lo ya pagado y clasificado no se repite)."""
        require(run_id)
        missing = [n for n, ok in (("APIFY_TOKEN", integrations()["apify"]), ("GROQ_API_KEY", integrations()["groq"])) if not ok]
        if missing:
            raise HTTPException(503, f"Falta configurar {' y '.join(missing)} en .env")
        runner.resume(run_id)
        return require(run_id)

    @app.post("/api/sector/deep/{run_id}/skip", status_code=202, tags=["sector"])
    def deep_skip(run_id: int) -> dict:
        """Pasa a los pasos siguientes (unificación e informe) con lo ya clasificado, sin esperar el cupo de Groq.
        Lo que falta clasificar queda pendiente: se completa con "Reanudar"."""
        require(run_id)
        runner.skip(run_id)
        return {"id": run_id, "skipping": True}

    @app.post("/api/sector/deep/{run_id}/stop", status_code=202, tags=["sector"])
    def deep_stop(run_id: int) -> dict:
        """Detiene el análisis: lo ya relevado, descargado y clasificado queda guardado y se arma un informe parcial."""
        require(run_id)
        if not runner.stop(run_id):
            raise HTTPException(409, f"El análisis #{run_id} no está en curso")
        return {"id": run_id, "stopping": True}

    @app.get("/api/sector/deep/{run_id}/problem", tags=["sector"])
    def deep_problem(run_id: int, theme: str, problem: str) -> dict:
        """Toda la evidencia de un problema del informe: cada cita con su negocio, estrellas y fecha."""
        run = require(run_id)
        sector = sector_key(run["params"]["sector"])
        rows = apply_groups(store.problem_rows(PROMPT_VERSION, run["params"].get("lead_ids") or []), store.label_groups(sector))
        quotes = problem_detail(rows, theme, problem)
        if not quotes:
            raise HTTPException(404, "Ese problema no aparece en este análisis")
        return {"theme": theme, "problem": problem, "quotes": quotes}
