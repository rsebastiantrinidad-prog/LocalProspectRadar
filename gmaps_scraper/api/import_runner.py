"""Agregar un prospecto puntual a partir de un link de Maps (CLI `import-url`): a diferencia de una
búsqueda, es un proceso corto que corre una sola vez, así que alcanza con esperarlo (no hace falta el
progreso en vivo ni el candado de detención de `SearchRunner`)."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

ImportCommandBuilder = Callable[[str, Path, Optional[int]], list[str]]  # (link, base, lista)

_RESULT_PREFIX = "RESULTADO "


def default_import_command(url: str, db_path: Path, list_id: Optional[int] = None) -> list[str]:
    cmd = [sys.executable, "-m", "gmaps_scraper.main", "import-url", url, "--db", str(db_path)]
    return cmd + ["--list-id", str(list_id)] if list_id else cmd


class PlaceImportError(Exception):
    """El proceso terminó sin poder agregar el negocio; el mensaje ya está pensado para mostrarlo tal cual."""


async def run_import(cmd: list[str], timeout_s: float = 90.0) -> dict:
    """Corre el comando y espera a que termine. Con éxito, devuelve `{"id", "name", "existed"}`
    (`existed` = ya estaba guardado y se actualizaron sus datos). Si falla, lanza `PlaceImportError`."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise PlaceImportError("Tardó demasiado en responder. Probá de nuevo en un momento.")

    lines = out.decode("utf-8", errors="replace").splitlines()
    for line in reversed(lines):
        if line.startswith(_RESULT_PREFIX):
            return json.loads(line[len(_RESULT_PREFIX):])
    # no hay línea de resultado: algo falló antes de llegar a guardar el negocio
    last = next((ln.strip() for ln in reversed(lines) if ln.strip()), "")
    raise PlaceImportError(last or "No se pudo leer esa ficha de Maps.")
