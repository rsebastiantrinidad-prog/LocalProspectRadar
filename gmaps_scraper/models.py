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
    lead_score: int = Field(default=0, ge=0, le=100)
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
