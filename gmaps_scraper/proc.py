"""Lanzar y cortar el buscador de Maps como proceso aparte (lo usan las búsquedas y el análisis del sector)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from gmaps_scraper.config import BASE_DIR

# (args de la búsqueda, run_id, archivo de parada, ruta de la base) -> línea de comandos
CommandBuilder = Callable[[list[str], int, Path, Path], list[str]]


def default_command(args: list[str], run_id: int, stop_file: Path, db_path: Path) -> list[str]:
    return [
        sys.executable, "-m", "gmaps_scraper.main", "scrape", *args,
        "--run-id", str(run_id), "--stop-file", str(stop_file), "--db", str(db_path),
    ]


def spawn(cmd: list[str], log_path: Path) -> subprocess.Popen:
    """Arranca el proceso con su salida en `log_path` (de ahí se lee el progreso)."""
    out = open(log_path, "wb")
    try:
        return subprocess.Popen(
            cmd,
            cwd=BASE_DIR,
            stdout=out,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        out.close()  # el hijo conserva su propio handle


def kill_tree(proc: subprocess.Popen) -> None:
    """Corta el proceso y sus hijos (el driver de Playwright y Chromium)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.kill()
