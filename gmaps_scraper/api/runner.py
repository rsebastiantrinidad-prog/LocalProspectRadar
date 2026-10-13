"""Ejecuta una búsqueda como subproceso y transmite su progreso a los clientes conectados (SSE).

La búsqueda corre en un proceso aparte (la CLI `gmaps_scraper.main scrape`): Playwright no
comparte el bucle de eventos del servidor, y si el servidor se reinicia no se contamina su estado.
El runner "mira" dos fuentes mientras el proceso vive:

- el archivo de log del proceso -> `RunProgress` lo traduce a fase, contadores y actividad;
- la tabla `run_results` -> cada negocio nuevo se emite completo (sin truncar), sin parsear texto.

Solo hay una búsqueda activa a la vez.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from gmaps_scraper.config import BASE_DIR
from gmaps_scraper.progress import RunProgress
from gmaps_scraper.storage.database import LeadDatabase

log = logging.getLogger("gmaps_scraper.api")

# (args de la búsqueda, run_id, archivo de parada, ruta de la base) -> línea de comandos
CommandBuilder = Callable[[list[str], int, Path, Path], list[str]]
SNAPSHOT_ACTIVITY = 60


def default_command(args: list[str], run_id: int, stop_file: Path, db_path: Path) -> list[str]:
    return [
        sys.executable, "-m", "gmaps_scraper.main", "scrape", *args,
        "--run-id", str(run_id), "--stop-file", str(stop_file), "--db", str(db_path),
    ]


def _kill_tree(proc: subprocess.Popen) -> None:
    """Corta el proceso y sus hijos (el driver de Playwright y Chromium)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.kill()


def _now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class ActiveRun:
    run_id: int
    proc: subprocess.Popen
    log_path: Path
    stop_file: Path
    limit: int
    started_at: str = field(default_factory=_now_iso)
    last_activity_at: str = field(default_factory=_now_iso)
    progress: RunProgress = field(default_factory=RunProgress)
    results_count: int = 0
    last_rowid: int = 0
    offset: int = 0
    partial: bytes = b""
    stop_requested_at: Optional[float] = None
    force_killed: bool = False
    last_snapshot: Optional[dict] = None
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    task: Optional[asyncio.Task] = None

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def publish(self, event: str, data: dict) -> None:
        for q in self.subscribers:
            q.put_nowait((event, data))


class SearchRunner:
    def __init__(
        self,
        db_path: Path,
        runs_dir: Path,
        command_builder: CommandBuilder = default_command,
        stop_grace_s: float = 30.0,
        poll_s: float = 0.4,
    ) -> None:
        self.db_path = Path(db_path)
        self.runs_dir = Path(runs_dir)
        self.command_builder = command_builder
        self.stop_grace_s = stop_grace_s
        self.poll_s = poll_s
        self._active: Optional[ActiveRun] = None

    @property
    def active(self) -> Optional[ActiveRun]:
        return self._active

    # ------------------------------------------------------------------ ciclo de vida

    def start(self, run_id: int, args: list[str], limit: int) -> ActiveRun:
        if self._active is not None:
            raise RuntimeError(f"Ya hay una búsqueda en curso (#{self._active.run_id})")
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.runs_dir / f"scrape_{datetime.now():%Y%m%d_%H%M%S}_{run_id}.log"
        stop_file = log_path.with_suffix(".stop")
        stop_file.unlink(missing_ok=True)

        cmd = self.command_builder(args, run_id, stop_file, self.db_path)
        log.info("Iniciando búsqueda #%d: %s", run_id, subprocess.list2cmdline(cmd))
        out = open(log_path, "wb")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=BASE_DIR,
                stdout=out,
                stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        finally:
            out.close()  # el hijo conserva su propio handle

        run = ActiveRun(run_id=run_id, proc=proc, log_path=log_path, stop_file=stop_file, limit=limit)
        self._active = run
        run.task = asyncio.get_running_loop().create_task(self._watch(run))
        return run

    def request_stop(self, run_id: int) -> bool:
        """Pide una detención ordenada: la CLI termina la ficha en curso, guarda y cierra sola."""
        run = self._active
        if run is None or run.run_id != run_id:
            return False
        if run.stop_requested_at is None:
            log.info("Detención pedida para la búsqueda #%d", run_id)
            run.stop_file.touch()
            run.stop_requested_at = time.monotonic()
            run.progress.stopping = True
            run.progress.phase = "Deteniendo: terminando la ficha en curso…"
            ev = {"ts": _now_hms(), "kind": "stop",
                  "text": "Deteniendo: terminando la ficha en curso y guardando lo encontrado"}
            run.progress.activity.append(ev)
            run.last_activity_at = _now_iso()
            run.publish("activity", ev)
            self._publish_progress(run)
        return True

    async def shutdown(self, wait_s: float = 10.0) -> None:
        """Al apagar el servidor: detiene la búsqueda en curso sin dejar procesos huérfanos."""
        run = self._active
        if run is None:
            return
        self.request_stop(run.run_id)
        deadline = time.monotonic() + wait_s
        while run.proc.poll() is None and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
        if run.proc.poll() is None:
            _kill_tree(run.proc)
        if run.task is not None:
            try:
                await asyncio.wait_for(run.task, timeout=15)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass

    # ------------------------------------------------------------------ estado

    def snapshot(self, run: ActiveRun) -> dict:
        return {
            "run_id": run.run_id,
            "status": "stopping" if run.progress.stopping else "running",
            "limit": run.limit,
            "results": run.results_count,
            "started_at": run.started_at,
            "last_activity_at": run.last_activity_at,
            **run.progress.snapshot(),
        }

    def full_snapshot(self, run: ActiveRun) -> dict:
        """Estado + últimas actividades: lo que necesita un cliente que se conecta a mitad de camino."""
        return {**self.snapshot(run), "activity": run.progress.activity[-SNAPSHOT_ACTIVITY:], "finished": False}

    def _publish_progress(self, run: ActiveRun) -> None:
        snap = self.snapshot(run)
        if snap != run.last_snapshot:
            run.last_snapshot = snap
            run.publish("progress", snap)

    # ------------------------------------------------------------------ seguimiento

    def _pump(self, run: ActiveRun) -> None:
        """Lee lo nuevo del log y de la base y lo publica a los suscriptores."""
        try:
            with open(run.log_path, "rb") as f:
                f.seek(run.offset)
                chunk = f.read()
        except FileNotFoundError:
            chunk = b""
        changed = False
        if chunk:
            run.offset += len(chunk)
            *lines, run.partial = (run.partial + chunk).split(b"\n")  # la última línea puede venir cortada
            for raw in lines:
                for ev in run.progress.feed(raw.decode("utf-8", errors="replace")):
                    run.publish("activity", ev)
                    changed = True

        with LeadDatabase(self.db_path) as db:
            rows = db.new_run_results(run.run_id, run.last_rowid)
        for row in rows:
            run.last_rowid = max(run.last_rowid, row.pop("_rowid"))
            run.results_count += 1
            run.publish("result", row)
            changed = True

        if changed:
            run.last_activity_at = _now_iso()
        self._publish_progress(run)

    async def _watch(self, run: ActiveRun) -> None:
        try:
            while True:
                finished = run.proc.poll() is not None
                self._pump(run)  # una última lectura después de que el proceso terminó
                if finished:
                    break
                if (run.stop_requested_at is not None and not run.force_killed
                        and time.monotonic() - run.stop_requested_at > self.stop_grace_s):
                    log.warning("La búsqueda #%d no cerró en %ds; se corta el proceso", run.run_id, self.stop_grace_s)
                    _kill_tree(run.proc)
                    run.force_killed = True
                await asyncio.sleep(self.poll_s)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Error siguiendo la búsqueda #%d", run.run_id)
        finally:
            self._finalize(run)

    def _finalize(self, run: ActiveRun) -> None:
        returncode = run.proc.poll()
        status = "error"
        try:
            with LeadDatabase(self.db_path) as db:
                row = db.get_run(run.run_id)
                status = row["status"] if row else "error"
                if status == "running":  # el proceso murió sin cerrar la búsqueda
                    status = "stopped" if run.stop_requested_at is not None else "error"
                    db.finish_run(run.run_id, status)
        except Exception:
            log.exception("No se pudo cerrar la búsqueda #%d en la base", run.run_id)
        run.stop_file.unlink(missing_ok=True)
        log.info("Búsqueda #%d terminada: %s (%d resultados, código %s)",
                 run.run_id, status, run.results_count, returncode)
        run.publish("done", {
            "run_id": run.run_id, "status": status, "results": run.results_count,
            "returncode": returncode, "stopped": run.stop_requested_at is not None,
        })
        if self._active is run:
            self._active = None
