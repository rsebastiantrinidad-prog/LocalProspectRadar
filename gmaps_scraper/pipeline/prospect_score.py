"""Puntajes de prospección: no "no tiene web", sino "probablemente necesite y compre una solución digital".

Dos puntajes separados (0-100), cada uno con su confianza y su "por qué":

- **Necesidad** (Digital Opportunity): cuánto margen de mejora digital tiene. Sin web propia, perfil de Maps
  incompleto, reseñas que hablan de información mala (horarios, ubicación) y quejas que se resuelven con tecnología.
- **Propensión** (Buy Propensity): qué tan probable es que el dueño compre. Ya usa Instagram o una plataforma,
  responde reseñas, tiene movimiento (reseñas), es contactable por WhatsApp. Contraintuitivo pero clave: el que ya
  está en Instagram cruzó la barrera de "internet no sirve para mi negocio"; el que no tiene nada muchas veces
  responde "hace 32 años que vendo acá y nunca necesité una página".

**Prioridad** = media geométrica de los dos (si uno es casi cero, la prioridad cae aunque el otro sea alto).

Una señal sin dato no cuenta como cero: no suma ni resta, y baja la confianza. Los pesos son una hipótesis
inicial: la idea es ajustarlos con los resultados reales del tablero (quién cerró y quién no).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

# Pesos dentro de cada puntaje (suman 100 cada uno).
NEED_WEIGHTS = {"web": 45, "maps": 20, "bad_info": 15, "pains": 20}
PROPENSITY_WEIGHTS = {"activity": 25, "digital": 25, "replies": 15, "traction": 15, "contact": 15, "rating": 5}

THRESHOLD = 50  # para los cuadrantes

QUADRANTS = {
    ("high", "high"): "ideal",      # necesita y probablemente compre
    ("high", "low"): "educar",      # necesita, pero hay que convencerlo (ciclo largo)
    ("low", "high"): "mejora",      # ya es digital: venta de mejora
    ("low", "low"): "descartar",
}

INSTAGRAM_STATES = ("activo", "poco_activo", "no_tiene")

_INFO_LABEL_RE = re.compile(r"horari|cerrad|cierr|abiert|direcci|ubicaci|informaci[oó]n", re.IGNORECASE)


@dataclass
class Signal:
    key: str
    value: Optional[float]   # 0 a 1; None = sin dato
    text: str                # lo que se le muestra al usuario
    effect: str              # "+" suma, "-" resta, "?" sin dato


def _web_need(website_type: Optional[str]) -> Signal:
    texts = {
        "none": (1.0, "No tiene web"),
        "social_media": (0.85, "Solo redes: sin web propia"),
        "aggregator": (0.7, "Depende de un directorio o plataforma"),
        "custom_domain": (0.1, "Ya tiene web propia"),
    }
    value, text = texts.get(website_type or "", (None, "Presencia web sin dato"))
    return Signal("web", value, text, "?" if value is None else "+" if value >= 0.5 else "-")


def _maps_need(profile: Optional[dict]) -> Signal:
    if not profile:
        return Signal("maps", None, "Perfil de Maps sin leer (se completa al volver a buscar)", "?")
    missing = []
    if not profile.get("hours"):
        missing.append("sin horarios")
    if not profile.get("about"):
        missing.append("sin «Acerca de»")
    if not (profile.get("booking") or profile.get("order") or profile.get("menu")):
        missing.append("sin reservas, pedidos ni menú")
    value = (2 * (not profile.get("hours")) + (not profile.get("about"))
             + (not (profile.get("booking") or profile.get("order") or profile.get("menu")))) / 4
    if missing:
        return Signal("maps", value, f"Maps incompleto: {', '.join(missing)}", "+")
    return Signal("maps", value, "Perfil de Maps completo", "-")


def _bad_info_need(pains: Optional[dict]) -> Signal:
    if not pains or pains.get("analyzed", 0) < 3:
        return Signal("bad_info", None, "Quejas sin leer", "?")
    n = pains.get("info", 0)
    if n:
        return Signal("bad_info", min(1.0, n / pains["analyzed"] * 4), f"Quejas por horarios o datos incorrectos ({n})", "+")
    return Signal("bad_info", 0.0, "Sin quejas por información incorrecta", "-")


def _pains_need(pains: Optional[dict]) -> Signal:
    if not pains or pains.get("analyzed", 0) < 3:
        return Signal("pains", None, "Quejas sin leer", "?")
    share = pains.get("solvable", 0) / pains["analyzed"]
    if share >= 0.2:
        return Signal("pains", min(1.0, share * 1.5), f"{round(share * 100)}% de sus quejas se resuelven con tecnología", "+")
    return Signal("pains", share, "Sus quejas casi no se resuelven con herramientas digitales", "-")


def _digital_propensity(website_type: Optional[str], raw_website: Optional[str], instagram: Optional[str]) -> Signal:
    if instagram == "activo":
        return Signal("digital", 1.0, "Instagram activo (revisado)", "+")
    if instagram == "poco_activo":
        return Signal("digital", 0.5, "Instagram poco activo (revisado)", "+")
    site = (raw_website or "").lower()
    if website_type == "social_media":
        red = "Instagram" if "instagram" in site else "Facebook" if "facebook" in site else "WhatsApp" if "wa.me" in site or "whatsapp" in site else "redes"
        return Signal("digital", 0.9, f"Usa {red} (enlazado en Maps)", "+")
    if website_type == "aggregator":
        return Signal("digital", 0.85, "Ya usa una plataforma (reservas, tienda o directorio)", "+")
    if website_type == "custom_domain":
        return Signal("digital", 0.8, "Ya invierte en lo digital (web propia)", "+")
    if instagram == "no_tiene":
        return Signal("digital", 0.1, "Sin presencia digital (revisado: no tiene Instagram)", "-")
    return Signal("digital", 0.25, "Sin presencia digital visible en Maps (revisá su Instagram)", "-")


def _replies_propensity(reputation: Optional[dict], pains: Optional[dict]) -> Signal:
    if pains and pains.get("analyzed", 0) >= 3:  # sus reseñas negativas leídas: el dato más firme
        rate = pains.get("replied", 0) / pains["analyzed"]
        if rate > 0:
            return Signal("replies", min(1.0, rate / 0.3), f"Responde reseñas ({round(rate * 100)}% de las negativas)", "+")
        return Signal("replies", 0.1, "No responde las reseñas negativas", "-")
    visible = (reputation or {}).get("reviews") or []
    if len(visible) >= 3:  # las pocas reseñas visibles sin sesión
        if any(r.get("owner_replied") for r in visible):
            return Signal("replies", 0.8, "Responde reseñas", "+")
        return Signal("replies", 0.2, "No responde sus reseñas visibles", "-")
    return Signal("replies", None, "Respuestas a reseñas sin dato", "?")


def _traction_propensity(reviews: Optional[int]) -> Signal:
    n = reviews or 0
    if n < 20:
        return Signal("traction", 0.1, f"Pocas reseñas ({n}): poco movimiento", "-")
    if n < 60:
        return Signal("traction", 0.45, f"{n} reseñas: algo de movimiento", "+")
    if n < 150:
        return Signal("traction", 0.75, f"{n} reseñas: tiene movimiento", "+")
    if n <= 800:
        return Signal("traction", 1.0, f"{n} reseñas: buen movimiento", "+")
    if n <= 2000:
        return Signal("traction", 0.8, f"{n:,} reseñas: negocio grande".replace(",", "."), "+")
    return Signal("traction", 0.55, f"{n:,} reseñas: muy grande, poco «starter»".replace(",", "."), "-")


def _is_mobile(phone: Optional[str]) -> bool:
    digits = re.sub(r"\D", "", phone or "")
    return (len(digits) == 13 and digits.startswith("0")) or digits.startswith("549")


def _contact_propensity(phone: Optional[str], raw_website: Optional[str]) -> Signal:
    if "wa.me" in (raw_website or "") or "whatsapp" in (raw_website or "").lower() or _is_mobile(phone):
        return Signal("contact", 1.0, "Celular / WhatsApp", "+")
    if phone:
        return Signal("contact", 0.6, "Teléfono fijo", "+")
    return Signal("contact", 0.0, "Sin teléfono", "-")


def _rating_propensity(rating: Optional[float]) -> Signal:
    if rating is None:
        return Signal("rating", None, "Rating sin dato", "?")
    shown = f"{rating:.1f}".replace(".", ",")
    if rating >= 4.3:
        return Signal("rating", 1.0, f"Rating {shown}", "+")
    if rating >= 4.0:
        return Signal("rating", 0.8, f"Rating {shown}", "+")
    if rating >= 3.5:
        return Signal("rating", 0.5, f"Rating {shown}", "-")
    return Signal("rating", 0.2, f"Rating bajo ({shown})", "-")


def _activity_propensity() -> Signal:
    # fase 2: las reseñas más nuevas por Apify. Las visibles sin sesión son las "más relevantes", no las recientes.
    return Signal("activity", None, "Actividad reciente sin medir (fase 2)", "?")


def _combine(signals: list[Signal], weights: dict[str, int]) -> tuple[Optional[int], float]:
    known = [s for s in signals if s.value is not None]
    total_w = sum(weights.values())
    known_w = sum(weights[s.key] for s in known)
    if not known_w:
        return None, 0.0
    score = sum(weights[s.key] * s.value for s in known) / known_w
    return round(score * 100), round(known_w / total_w, 2)


def _reasons(signals: list[Signal], weights: dict[str, int]) -> list[dict]:
    ordered = sorted(signals, key=lambda s: (s.effect == "?", -weights[s.key]))
    return [{"text": s.text, "effect": s.effect} for s in ordered]


def score_prospect(lead: dict, reputation: Optional[dict] = None, pains: Optional[dict] = None,
                   instagram: Optional[str] = None) -> dict:
    """`lead`: fila de un negocio (website_type, raw_website, phone, reviews_count, rating, maps_profile).
    `reputation`: lo visible en Maps sin sesión. `pains`: sus reseñas negativas leídas (analyzed, solvable, info,
    replied). `instagram`: lo cargado a mano (activo | poco_activo | no_tiene)."""
    need_signals = [
        _web_need(lead.get("website_type")),
        _maps_need(lead.get("maps_profile")),
        _bad_info_need(pains),
        _pains_need(pains),
    ]
    prop_signals = [
        _activity_propensity(),
        _digital_propensity(lead.get("website_type"), lead.get("raw_website"), instagram),
        _replies_propensity(reputation, pains),
        _traction_propensity(lead.get("reviews_count")),
        _contact_propensity(lead.get("phone"), lead.get("raw_website")),
        _rating_propensity(lead.get("rating")),
    ]
    need, need_conf = _combine(need_signals, NEED_WEIGHTS)
    prop, prop_conf = _combine(prop_signals, PROPENSITY_WEIGHTS)
    priority = round(math.sqrt(need * prop)) if need is not None and prop is not None else None
    quadrant = None
    if need is not None and prop is not None:
        quadrant = QUADRANTS[("high" if need >= THRESHOLD else "low", "high" if prop >= THRESHOLD else "low")]
    return {
        "priority": priority, "quadrant": quadrant,
        "need": need, "need_confidence": need_conf, "need_reasons": _reasons(need_signals, NEED_WEIGHTS),
        "propensity": prop, "propensity_confidence": prop_conf,
        "propensity_reasons": _reasons(prop_signals, PROPENSITY_WEIGHTS),
    }



def is_info_label(label: str) -> bool:
    """Una queja que habla de información mal cargada (horarios, abierto/cerrado, dirección)."""
    return bool(_INFO_LABEL_RE.search(label or ""))
