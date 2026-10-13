"""Normalización y deduplicación de leads en memoria (precargable desde la DB)."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Iterable, Optional
from urllib.parse import unquote

_PLACE_KEY_RE = re.compile(r"!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)")


def normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-z0-9]+", " ", value.lower())
    return value.strip()


def normalize_phone(phone: Optional[str]) -> Optional[str]:
    """Últimos 10 dígitos: unifica '+54 9 11 ...', '011 ...' y '11 ...'."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 6:
        return None
    return digits[-10:]


def extract_place_key(maps_url: Optional[str]) -> Optional[str]:
    """ID estable de la ficha de Maps (feature id '0x...:0x...') o la URL sin query como fallback."""
    if not maps_url:
        return None
    url = unquote(maps_url)
    match = _PLACE_KEY_RE.search(url)
    if match:
        return match.group(1).lower()
    if "/maps/place/" in url:
        return url.split("?")[0].split("/data=")[0]
    return None


def _coords_key(lat: Optional[float], lon: Optional[float], decimals: int) -> str:
    if lat is None or lon is None:
        return ""
    return f"{lat:.{decimals}f},{lon:.{decimals}f}"


def make_lead_id(name: str, phone: Optional[str], lat: Optional[float], lon: Optional[float]) -> str:
    raw = f"{normalize_text(name)}|{normalize_phone(phone) or ''}|{_coords_key(lat, lon, 5)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class Deduplicator:
    """Detecta duplicados por id, feature id de Maps, teléfono, nombre+dirección o nombre+coordenadas."""

    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._place_keys: set[str] = set()
        self._phones: set[str] = set()
        self._name_keys: set[str] = set()

    @classmethod
    def from_records(cls, records: Iterable[dict]) -> "Deduplicator":
        dedup = cls()
        for rec in records:
            dedup.add(rec)
        return dedup

    def __len__(self) -> int:
        return len(self._ids)

    @staticmethod
    def _name_keys_for(rec: dict) -> list[str]:
        name = normalize_text(rec.get("name"))
        if not name:
            return []
        keys = []
        address = normalize_text(rec.get("address"))
        if address:
            keys.append(f"{name}|addr|{address}")
        coords = _coords_key(rec.get("latitude"), rec.get("longitude"), 4)
        if coords:
            keys.append(f"{name}|geo|{coords}")
        return keys

    def has_place(self, maps_url: Optional[str]) -> bool:
        key = extract_place_key(maps_url)
        return key is not None and key in self._place_keys

    def duplicate_reason(self, rec: dict) -> Optional[str]:
        if rec.get("id") in self._ids:
            return "id"
        if self.has_place(rec.get("maps_url")):
            return "maps_place"
        phone = normalize_phone(rec.get("phone"))
        if phone and phone in self._phones:
            return "phone"
        if any(k in self._name_keys for k in self._name_keys_for(rec)):
            return "name"
        return None

    def add(self, rec: dict) -> None:
        if rec.get("id"):
            self._ids.add(rec["id"])
        place_key = extract_place_key(rec.get("maps_url"))
        if place_key:
            self._place_keys.add(place_key)
        phone = normalize_phone(rec.get("phone"))
        if phone:
            self._phones.add(phone)
        self._name_keys.update(self._name_keys_for(rec))
