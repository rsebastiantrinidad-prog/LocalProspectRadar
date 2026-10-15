"""Modelos de datos Pydantic y enums."""
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class WebsiteType(str, Enum):
    NONE = "none"                     # Sin enlace registrado
    SOCIAL_MEDIA = "social_media"     # Instagram, Facebook, Linktree, WhatsApp
    AGGREGATOR = "aggregator"         # PedidosYa, Rappi, Páginas Amarillas
    CUSTOM_DOMAIN = "custom_domain"   # Dominio propio (.com, .com.ar, etc.)


class LeadRecord(BaseModel):
    id: str  # Hash único: sha256(name + phone + lat_lon)
    name: str
    query_category: str
    detected_category: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    raw_website: Optional[str] = None
    website_type: WebsiteType
    rating: Optional[float] = None
    reviews_count: int = 0
    price_level: Optional[str] = None  # $, $$, $$$
    is_claimed: bool = False
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    maps_url: Optional[str] = None
    # qué tan completo está el perfil de Maps: {"hours", "about", "booking", "order", "menu"} (None = no se leyó)
    maps_profile: Optional[dict] = None
    lead_score: int = Field(default=0, ge=0, le=100)
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SampleReview(BaseModel):
    """Reseña de muestra. Sin nombre ni foto del autor: son datos personales y no hacen falta."""

    stars: Optional[int] = None
    date: Optional[str] = None  # texto relativo de Maps, ej. "Hace 3 meses"
    text: Optional[str] = None
    owner_replied: bool = False


class Reputation(BaseModel):
    """Lo que Maps muestra a un visitante anónimo sobre las reseñas de un negocio."""

    stars: dict[int, int] = Field(default_factory=dict)  # {1: cantidad, ..., 5: cantidad}
    topics: list[tuple[str, int]] = Field(default_factory=list)  # temas que Google extrae, con su cantidad
    reviews: list[SampleReview] = Field(default_factory=list)  # las pocas reseñas visibles sin sesión

    @property
    def total(self) -> int:
        return sum(self.stars.values())

    @property
    def negative_ratio(self) -> Optional[float]:
        """Proporción de reseñas de 1 y 2 estrellas (el "índice de quejas")."""
        return round((self.stars.get(1, 0) + self.stars.get(2, 0)) / self.total, 4) if self.total else None

    @property
    def positive_ratio(self) -> Optional[float]:
        """Proporción de reseñas de 4 y 5 estrellas (el "ratio de recomendación")."""
        return round((self.stars.get(4, 0) + self.stars.get(5, 0)) / self.total, 4) if self.total else None

    def to_public(self) -> dict:
        """Forma que usa la API: claves de estrellas como texto y razones ya calculadas."""
        return {
            "stars": {str(k): self.stars.get(k, 0) for k in range(1, 6)},
            "total": self.total,
            "negative_ratio": self.negative_ratio,
            "positive_ratio": self.positive_ratio,
            "topics": [{"topic": t, "count": c} for t, c in self.topics],
            "reviews": [r.model_dump() for r in self.reviews],
        }
