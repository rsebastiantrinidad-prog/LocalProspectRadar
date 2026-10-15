"""Cupo diario de Groq: cuánto queda antes de empezar un análisis, para no pagar reseñas que no se van a
poder leer hoy.

Groq no informa cuánto queda del cupo diario, así que se lleva la cuenta acá:
- cada llamada registra lo que Groq descuenta: el prompt más el máximo de respuesta pedido (no solo lo usado);
- cuando Groq corta por cupo diario, su mensaje dice cuánto se usó ("Used 199241"): eso calibra la cuenta;
- el cupo se recarga de a poco, como un balde que se llena con el límite diario repartido en 24 h (no a una
  hora fija). Así se comportan los encabezados de Groq: 5 pedidos usados de 1.000 por día tardan 7m12s en
  recuperarse (5 × 86,4 s), y las esperas que pide al cortar cuadran con ~8.300 tokens por hora.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from typing import Optional

from gmaps_scraper.deep.store import DeepStore

log = logging.getLogger(__name__)

DEFAULT_DAILY_TOKENS = 200_000   # plan gratuito de Groq para gpt-oss-120b
DAY_S = 86_400
HISTORY_S = 2 * DAY_S            # el balde se llena en 24 h: con 48 h de historia alcanza
DEFAULT_PER_REVIEW = 290         # tokens del cupo por reseña: medido con el corte de Groq del 14/10 (lotes de 15)
MIN_REVIEWS_TO_MEASURE = 50


class GroqBudget:
    def __init__(self, store: DeepStore, clock=time.time, default_limit: int = DEFAULT_DAILY_TOKENS) -> None:
        self.store = store
        self._clock = clock
        self.default_limit = default_limit
        self._lock = threading.Lock()
        try:
            seeded = store.seed_usage(clock() - HISTORY_S, DEFAULT_PER_REVIEW)
            if seeded:
                log.info("Cupo de Groq: uso reciente reconstruido desde el historial (%d minutos)", seeded)
        except Exception:  # noqa: BLE001 - sin historia, se asume el cupo completo
            log.exception("No se pudo reconstruir el uso reciente de Groq")

    # -- registro (lo llaman el clasificador y el unificador; nunca debe cortar un análisis)

    def record_usage(self, tokens: int, reviews: int = 0) -> None:
        if tokens <= 0:
            return
        try:
            self.store.add_usage(self._clock(), tokens, reviews)
        except Exception:  # noqa: BLE001
            log.exception("No se pudo registrar el uso de Groq")

    def record_limit(self, used: Optional[int], limit: Optional[int]) -> None:
        if used is None:
            return
        try:
            self.store.add_limit(self._clock(), used, limit or self.daily_limit())
        except Exception:  # noqa: BLE001
            log.exception("No se pudo registrar el corte de Groq")

    # -- lectura

    def daily_limit(self) -> int:
        last = self.store.last_limit()
        return last[2] if last else self.default_limit

    def available(self, now: Optional[float] = None) -> dict:
        """Tokens disponibles ahora: el balde se recarga a límite/24 h y cada llamada lo vacía un poco."""
        now = self._clock() if now is None else now
        limit = self.daily_limit()
        rate = limit / DAY_S
        last = self.store.last_limit()
        calibrated = bool(last and last[0] > now - HISTORY_S)
        t, level = (last[0], last[2] - last[1]) if calibrated else (now - HISTORY_S, float(limit))
        for at, tokens in self.store.usage_since(t):
            if at > now:
                break
            level = min(limit, level + rate * (at - t)) - tokens
            t = at
        level = max(0.0, min(limit, level + rate * (now - t)))
        return {"daily_limit": limit, "available": int(level), "per_hour": round(rate * 3600), "calibrated": calibrated}

    def tokens_per_review(self) -> int:
        """Medido con lo clasificado (incluye la unificación de etiquetas). Sin datos, un valor típico."""
        tokens, reviews = self.store.usage_totals(self._clock() - 30 * DAY_S)
        return round(tokens / reviews) if reviews >= MIN_REVIEWS_TO_MEASURE else DEFAULT_PER_REVIEW

    def plan(self, reviews: int, businesses: int, reviews_per_business: int, text_share: float) -> dict:
        """¿Entra en el cupo de hoy un análisis que clasificaría hasta `reviews` reseñas? Si no, cómo achicarlo."""
        state = self.available()
        per_review = self.tokens_per_review()
        needed = reviews * per_review
        fits_now = state["available"] // per_review
        rate = state["daily_limit"] / DAY_S
        missing = max(0, needed - state["available"])
        out = {
            **state, "tokens_per_review": per_review, "reviews": reviews, "tokens_needed": needed,
            "fits": missing == 0, "reviews_now": int(fits_now),
            # si arranca ahora, lo que no entra avanza al ritmo de la recarga
            "extra_s": round(missing / rate) if missing else 0,
            # o esperar a que el balde tenga todo (solo si el análisis entra en un día de cupo)
            "wait_s": round(missing / rate) if missing and needed <= state["daily_limit"] else (0 if not missing else None),
            "suggest": None,
        }
        if missing and fits_now:
            per_business = max(1, reviews_per_business * text_share)
            fewer_businesses = int(fits_now // per_business)
            fewer_reviews = int(fits_now // max(1, businesses * text_share) // 5 * 5)
            out["suggest"] = {
                "max_businesses": fewer_businesses if fewer_businesses >= 1 else None,
                "reviews_per_business": fewer_reviews if fewer_reviews >= 5 else None,
            }
        return out


def reviews_upper_bound(businesses: int, reviews_per_business: int, text_share: float) -> int:
    return math.ceil(businesses * reviews_per_business * text_share)
