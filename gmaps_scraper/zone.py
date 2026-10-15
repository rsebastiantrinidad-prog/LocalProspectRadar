"""Descripción y parámetros de una búsqueda, compartidos por la CLI y la API."""
from __future__ import annotations

from dataclasses import dataclass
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
    min_reviews: int = 0, max_reviews: Optional[int] = None,
    min_rating: Optional[float] = None, max_rating: Optional[float] = None,
) -> dict:
    """Parámetros que se guardan con cada búsqueda (sirven para redibujar la zona en el mapa y repetirla)."""
    return {
        "limit": limit, "radius_km": radius_km, "step_km": step_km, "zoom": zoom,
        "location": location, "lat": lat, "lon": lon, "bbox": bbox,
        "min_reviews": min_reviews, "max_reviews": max_reviews,
        "min_rating": min_rating, "max_rating": max_rating,
    }


def _stars(value: float) -> str:
    return f"{value:g}".replace(".", ",")


@dataclass(frozen=True)
class RatingRange:
    """Rango de estrellas (rating de Google, 1 a 5) que tiene que tener un negocio para entrar en la búsqueda."""
    min: Optional[float] = None
    max: Optional[float] = None

    @property
    def active(self) -> bool:
        return self.min is not None or self.max is not None

    def contains(self, rating: Optional[float]) -> bool:
        """En la ficha: un negocio sin rating (sin reseñas) no entra en un rango de estrellas."""
        if rating is None:
            return not self.active
        return (self.min is None or rating >= self.min) and (self.max is None or rating <= self.max)

    def accepts(self, rating: Optional[float]) -> bool:
        """Para la lista de resultados: si no se pudo leer el rating, se abre la ficha y se decide ahí."""
        return rating is None or self.contains(rating)

    def describe(self) -> str:
        if self.min is not None and self.max is not None:
            return f"{_stars(self.min)} a {_stars(self.max)} estrellas"
        if self.min is not None:
            return f"{_stars(self.min)} estrellas o más"
        return f"hasta {_stars(self.max)} estrellas" if self.max is not None else "cualquier rating"


@dataclass(frozen=True)
class ReviewRange:
    """Rango de reseñas en Google que tiene que tener un negocio para entrar en la búsqueda."""
    min: int = 0
    max: Optional[int] = None  # None = sin tope

    @property
    def active(self) -> bool:
        return self.min > 0 or self.max is not None

    def contains(self, reviews: int) -> bool:
        return reviews >= self.min and (self.max is None or reviews <= self.max)

    def accepts(self, reviews: Optional[int]) -> bool:
        """Para la lista de resultados: si no se pudo leer la cantidad, se abre la ficha y se decide ahí."""
        return reviews is None or self.contains(reviews)

    def describe(self) -> str:
        if self.max is not None:
            return f"{self.min} a {self.max} reseñas" if self.min else f"hasta {self.max} reseñas"
        return f"{self.min} reseñas o más" if self.min else "cualquier cantidad de reseñas"
