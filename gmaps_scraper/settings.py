"""Configuración sensible (claves de API) desde variables de entorno o un archivo `.env` local.

El archivo `.env` no se versiona (está en .gitignore). Las variables de entorno reales tienen
prioridad sobre el archivo. Nada de esto se devuelve por la API: solo se informa si está configurado.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from gmaps_scraper.config import BASE_DIR

ENV_FILE = BASE_DIR / ".env"


def parse_env_file(path: Path) -> dict[str, str]:
    """Lee líneas `CLAVE=valor` (admite comentarios con # y valores entre comillas)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def get_setting(name: str, default: Optional[str] = None, env_file: Path = ENV_FILE) -> Optional[str]:
    """Valor de `name`: primero el entorno, después `.env`. Vacío cuenta como no configurado."""
    from_env = os.environ.get(name, "").strip()
    if from_env:
        return from_env
    return parse_env_file(env_file).get(name, "").strip() or default


def is_configured(name: str, env_file: Path = ENV_FILE) -> bool:
    return get_setting(name, env_file=env_file) is not None
