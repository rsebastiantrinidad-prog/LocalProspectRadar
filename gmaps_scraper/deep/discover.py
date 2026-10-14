"""Relevamiento de negocios para el análisis del sector.

Corre el mismo buscador de Maps que "Buscar negocios" (gratis, con lectura de reputación), pero sobre una
base aparte (`data/sector.db`): el análisis del sector define su propio rubro y zona y no se mezcla con
las búsquedas de prospectos.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from gmaps_scraper.core.grid import grid_from_center
from gmaps_scraper.proc import CommandBuilder, default_command, kill_tree, spawn
from gmaps_scraper.progress import RunProgress
from gmaps_scraper.storage.database import LeadDatabase
from gmaps_scraper.zone import describe_zone, run_params

log = logging.getLogger(__name__)

STEP_KM = 2.0               # puntos más separados que en Buscar: alcanzan para juntar negocios del rubro
ZOOM = 14
SECONDS_PER_SEARCH = 25.0   # cargar el listado de Maps en un punto
SECONDS_PER_BUSINESS = 5.0  # abrir la ficha y leer la reputación


class DiscoverError(RuntimeError):
    pass


@dataclass
class Discovery:
    run_id: int
    rows: list[dict]
    stopped: bool


def search_points(lat: float, lon: float, radius_km: float) -> int:
    return len(grid_from_center(lat, lon, radius_km, STEP_KM))


def estimate_minutes(points: int, limit: int) -> float:
    """Tope de tiempo: el buscador corta antes si junta `limit` negocios en los primeros puntos."""
    return round((points * SECONDS_PER_SEARCH + limit * SECONDS_PER_BUSINESS) / 60, 1)


def discover(
    db_path: Path,
    runs_dir: Path,
    category: str,
    lat: float,
    lon: float,
    radius_km: float,
    limit: int,
    *,
    command_builder: CommandBuilder = default_command,
    should_stop: Callable[[], bool] = lambda: False,
    on_progress: Optional[Callable[[dict], None]] = None,
    poll_s: float = 0.5,
    stop_grace_s: float = 30.0,
) -> Discovery:
    """Busca hasta `limit` negocios del rubro en la zona y devuelve los resultados (con su reputación)."""
    with LeadDatabase(db_path) as db:
        run_id = db.create_run([category], describe_zone(None, lat, lon, radius_km, None),
                               run_params(limit=limit, radius_km=radius_km, step_km=STEP_KM, zoom=ZOOM,
                                          location=None, lat=lat, lon=lon, bbox=None))
    runs_dir.mkdir(parents=True, exist_ok=True)
    log_path = runs_dir / f"sector_{datetime.now():%Y%m%d_%H%M%S}_{run_id}.log"
    stop_file = log_path.with_suffix(".stop")
    stop_file.unlink(missing_ok=True)
    args = ["--category", category, "--limit", str(limit), "--step-km", str(STEP_KM), "--zoom", str(ZOOM),
            "--radius-km", str(radius_km), "--lat", repr(lat), "--lon", repr(lon)]
    proc = spawn(command_builder(args, run_id, stop_file, db_path), log_path)
    log.info("Relevamiento del sector #%d: %s en %.1f km alrededor de %s, %s (máx. %d)", run_id, category, radius_km, lat, lon, limit)

    progress, offset, partial = RunProgress(), 0, b""
    stop_at: Optional[float] = None
    try:
        while True:
            finished = proc.poll() is not None
            try:
                with open(log_path, "rb") as f:
                    f.seek(offset)
                    chunk = f.read()
            except FileNotFoundError:
                chunk = b""
            if chunk:
                offset += len(chunk)
                *lines, partial = (partial + chunk).split(b"\n")
                for raw in lines:
                    progress.feed(raw.decode("utf-8", errors="replace"))
            with LeadDatabase(db_path) as db:
                found = (db.get_run(run_id) or {}).get("results_count", 0)
            if on_progress:
                on_progress({"found": found, "limit": limit, "phase": progress.phase,
                             "search": {"current": progress.search_current, "total": progress.search_total}})
            if finished:
                break
            if stop_at is None and should_stop():
                stop_file.touch()  # el buscador termina la ficha en curso y cierra guardando lo encontrado
                stop_at = time.monotonic()
            elif stop_at is not None and time.monotonic() - stop_at > stop_grace_s:
                log.warning("El relevamiento #%d no cerró en %ds; se corta el proceso", run_id, stop_grace_s)
                kill_tree(proc)
            time.sleep(poll_s)
    finally:
        if proc.poll() is None:
            kill_tree(proc)
        stop_file.unlink(missing_ok=True)

    with LeadDatabase(db_path) as db:
        if (db.get_run(run_id) or {}).get("status") == "running":  # el proceso murió sin cerrar la búsqueda
            db.finish_run(run_id, "stopped" if stop_at is not None else "error")
        rows = db.run_results(run_id)
    if proc.returncode and not rows and stop_at is None:
        raise DiscoverError(f"El buscador de Maps terminó con error (código {proc.returncode}); ver el log {log_path.name}")
    return Discovery(run_id, rows, stopped=stop_at is not None)
