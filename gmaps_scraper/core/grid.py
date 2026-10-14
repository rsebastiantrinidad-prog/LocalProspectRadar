"""Generador de coordenadas y subcuadrículas para búsquedas por zona."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote_plus

from gmaps_scraper.config import DEFAULT_ZOOM, GRID_STEP_KM, MAPS_BASE_URL, MAPS_LANGUAGE

KM_PER_DEG_LAT = 111.32
EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lon: float


def haversine_km(a: GeoPoint, b: GeoPoint) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def _deg_steps(lat: float, step_km: float) -> tuple[float, float]:
    dlat = step_km / KM_PER_DEG_LAT
    dlon = step_km / (KM_PER_DEG_LAT * max(math.cos(math.radians(lat)), 1e-6))
    return dlat, dlon


def grid_from_center(lat: float, lon: float, radius_km: float, step_km: float = GRID_STEP_KM) -> list[GeoPoint]:
    """Puntos espaciados `step_km` dentro de un círculo, ordenados del centro hacia afuera."""
    if step_km <= 0:
        raise ValueError("step_km debe ser mayor que 0")
    center = GeoPoint(lat, lon)
    if radius_km <= 0:
        return [center]

    dlat, dlon = _deg_steps(lat, step_km)
    n = math.ceil(radius_km / step_km)
    points = [
        GeoPoint(round(lat + i * dlat, 6), round(lon + j * dlon, 6))
        for i in range(-n, n + 1)
        for j in range(-n, n + 1)
    ]
    points = [p for p in points if haversine_km(center, p) <= radius_km + 1e-9]
    return sorted(points, key=lambda p: haversine_km(center, p))


def grid_from_bbox(
    min_lat: float, max_lat: float, min_lon: float, max_lon: float, step_km: float = GRID_STEP_KM
) -> list[GeoPoint]:
    """Puntos espaciados `step_km` dentro de un bounding box, ordenados desde su centro."""
    if step_km <= 0:
        raise ValueError("step_km debe ser mayor que 0")
    if min_lat > max_lat or min_lon > max_lon:
        raise ValueError("Bounding box inválido: min debe ser <= max")

    mid = GeoPoint((min_lat + max_lat) / 2, (min_lon + max_lon) / 2)
    dlat, dlon = _deg_steps(mid.lat, step_km)
    rows = max(1, math.floor((max_lat - min_lat) / dlat) + 1)
    cols = max(1, math.floor((max_lon - min_lon) / dlon) + 1)
    # Centra la cuadrícula dentro del box para no dejar un borde vacío de un solo lado.
    lat0 = min_lat + ((max_lat - min_lat) - (rows - 1) * dlat) / 2
    lon0 = min_lon + ((max_lon - min_lon) - (cols - 1) * dlon) / 2
    points = [
        GeoPoint(round(lat0 + i * dlat, 6), round(lon0 + j * dlon, 6))
        for i in range(rows)
        for j in range(cols)
    ]
    return sorted(points, key=lambda p: haversine_km(mid, p))


_DECIMAL_PAIR_RE = re.compile(r"(-?\d{1,3}(?:[.,]\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:[.,]\d+)?)")
_MAPS_PLACE_RE = re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)")
_MAPS_AT_RE = re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")
# Signos menos tipográficos que aparecen al copiar coordenadas de páginas web o documentos.
_MINUS_SIGNS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2012": "-"})
_DMS_RE = re.compile(
    r"(\d{1,3})\s*°\s*(\d{1,2})\s*['′]\s*(\d{1,2}(?:[.,]\d+)?)\s*(?:\"|″|'')?\s*([NSEWO])", re.IGNORECASE
)


def _dms_to_decimal(deg: str, minutes: str, seconds: str, hemi: str) -> float:
    value = int(deg) + int(minutes) / 60 + float(seconds.replace(",", ".")) / 3600
    return -value if hemi.upper() in ("S", "W", "O") else value


def parse_coordinate(text: str) -> GeoPoint:
    """Interpreta una coordenada pegada desde Google Maps.

    Acepta "-31.4201, -64.1888", "-31.4201 -64.1888", links de Maps (con !3d/!4d o @lat,lon)
    y grados/minutos/segundos: 31°25'12.4"S 64°11'19.7"W.
    """
    raw = (text or "").strip().translate(_MINUS_SIGNS)
    if not raw:
        raise ValueError("Coordenada vacía")

    for regex in (_MAPS_PLACE_RE, _MAPS_AT_RE):
        if match := regex.search(raw):
            lat, lon = float(match.group(1)), float(match.group(2))
            break
    else:
        dms = _DMS_RE.findall(raw)
        if len(dms) == 2:
            first, second = (_dms_to_decimal(*d) for d in dms)
            lat, lon = (first, second) if dms[0][3].upper() in ("N", "S") else (second, first)
        elif match := _DECIMAL_PAIR_RE.search(raw):
            # Si la coma es separador decimal ("-31,42 -64,18") el regex igual separa por el espacio.
            lat, lon = (float(g.replace(",", ".")) for g in match.groups())
        else:
            raise ValueError(f"No se reconoce la coordenada: '{raw}'")

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"Coordenada fuera de rango: {lat}, {lon}")
    return GeoPoint(lat, lon)


def bbox_from_center(lat: float, lon: float, side_km: float) -> tuple[float, float, float, float]:
    """Cuadrado de `side_km` de lado centrado en (lat, lon): (min_lat, max_lat, min_lon, max_lon)."""
    if side_km <= 0:
        raise ValueError("El lado del cuadrado debe ser mayor que 0")
    dlat, dlon = _deg_steps(lat, side_km / 2)
    return (round(lat - dlat, 6), round(lat + dlat, 6), round(lon - dlon, 6), round(lon + dlon, 6))


def build_search_url(query: str, point: Optional[GeoPoint] = None, zoom: int = DEFAULT_ZOOM) -> str:
    url = f"{MAPS_BASE_URL}/search/{quote_plus(query)}"
    if point is not None:
        url += f"/@{point.lat},{point.lon},{zoom}z"
    return f"{url}?hl={MAPS_LANGUAGE}"
