"""Descripción y parámetros de una búsqueda, compartidos por la CLI y la API."""
from __future__ import annotations

from typing import Optional

from gmaps_scraper.config import DEFAULT_CATEGORIES


def normalize_categories(values: Optional[list[str]]) -> list[str]:
    """Acepta rubros repetidos o separados por coma; sin rubros devuelve la lista por defecto."""
    seen: dict[str, None] = {}
    for value in values or []:
        for part in value.split(","):
            part = part.strip()
            if part and part.lower() not in (k.lower() for k in seen):
                seen[part] = None
    return list(seen) or list(DEFAULT_CATEGORIES)


def describe_zone(
    location: Optional[str], lat: Optional[float], lon: Optional[float], radius_km: float, bbox: Optional[str]
) -> str:
    """Texto legible de la zona, el que se muestra en el historial de búsquedas."""
    if bbox:
        return f"Bounding box {bbox}"
    if lat is not None and lon is not None:
        if radius_km > 0:
            return f"{radius_km:g} km alrededor de {lat:.6f}, {lon:.6f}"
        return f"{lat:.6f}, {lon:.6f}"
    return (location or "") + (f" (+{radius_km:g} km)" if radius_km > 0 else "")


def run_params(
    *, limit: int, radius_km: float, step_km: float, zoom: int,
    location: Optional[str], lat: Optional[float], lon: Optional[float], bbox: Optional[str],
) -> dict:
    """Parámetros que se guardan con cada búsqueda (sirven para redibujar la zona en el mapa)."""
    return {
        "limit": limit, "radius_km": radius_km, "step_km": step_km, "zoom": zoom,
        "location": location, "lat": lat, "lon": lon, "bbox": bbox,
    }
