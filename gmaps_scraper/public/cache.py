"""Descarga y guarda en disco los datos públicos que se cruzan con el panel.

Son archivos que cambian poco (el IPC es mensual, los establecimientos anuales): se bajan una vez y se
reutilizan hasta que vencen. Si la descarga falla y hay una copia vieja, se usa la vieja: mejor un dato
de hace un mes que ninguno.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import httpx

log = logging.getLogger(__name__)

Fetcher = Callable[[str], bytes]
DAY_S = 86_400


class PublicDataError(Exception):
    """No se pudo obtener un dato público (sin conexión, la fuente cambió, etc.)."""


def http_get(url: str) -> bytes:
    r = httpx.get(url, timeout=90, follow_redirects=True, headers={"User-Agent": "LocalProspectRadar/1.0"})
    r.raise_for_status()
    return r.content


class PublicCache:
    def __init__(self, folder: Path | str, fetch: Fetcher = http_get) -> None:
        self.folder = Path(folder)
        self.fetch = fetch
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, name: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(name, threading.Lock())

    def path(self, name: str, url: str, max_age_days: float) -> Path:
        """El archivo `name`, descargado de `url` si no está o tiene más de `max_age_days`."""
        target = self.folder / name
        with self._lock(name):  # dos pedidos a la vez no bajan dos veces lo mismo
            if target.exists() and time.time() - target.stat().st_mtime < max_age_days * DAY_S:
                return target
            try:
                data = self.fetch(url)
            except Exception as e:  # noqa: BLE001 - cualquier falla de red o del servidor
                if target.exists():
                    log.warning("No se pudo actualizar %s (%s): se usa la copia guardada", name, e)
                    return target
                raise PublicDataError(f"No se pudo descargar {name} ({e})") from e
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
            tmp.write_bytes(data)
            tmp.replace(target)
            log.info("Datos públicos actualizados: %s (%d KB)", name, len(data) // 1024)
            return target
