"""Descarga de reseñas negativas con Apify (actor Google Maps Reviews Scraper).

El actor ordena por menor calificación (`lowestRanking`), así que pedir exactamente la cantidad de reseñas
de 1 a 3★ que muestra el histograma trae las negativas sin pagar por las positivas. Cada corrida pide la
misma cantidad para todos sus negocios: se agrupan por esa cantidad y se corren varias en paralelo.

De cada reseña se guarda solo id, estrellas, texto, fecha y si respondió el dueño: nada del autor
(además se pide `personalData: false`).
"""
from __future__ import annotations

import logging
import re
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from gmaps_scraper.pipeline.deduplicator import extract_place_key
from gmaps_scraper.providers.apify import REVIEWS_ACTOR, ApifyClient, ApifyError

log = logging.getLogger(__name__)

REVIEW_COST_USD = 0.0006       # medido: precio por reseña del actor
RUN_COST_USD = 0.00005         # cargo fijo por corrida
PLACES_PER_RUN = 8             # negocios por corrida: corridas más chicas terminan antes y se paralelizan
PARALLEL_RUNS = 3

_FEATURE_ID = re.compile(r"(0x[0-9a-f]+):(0x[0-9a-f]+)")


def place_ids(maps_url: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(fid, cid) de la ficha a partir de nuestra URL de Maps: Apify devuelve los mismos dos ids.

    El cid es el segundo número del feature id ('0x..:0x..') pasado a decimal."""
    key = extract_place_key(maps_url) or ""
    m = _FEATURE_ID.fullmatch(key)
    if not m:
        return None, None
    return f"{m.group(1)}:{m.group(2)}", str(int(m.group(2), 16))


def estimate_cost(reviews: int, runs: int) -> float:
    return round(reviews * REVIEW_COST_USD + runs * RUN_COST_USD, 4)


def run_input(urls: list[str], max_reviews: int) -> dict:
    return {
        "startUrls": [{"url": u} for u in urls],
        "maxReviews": max_reviews,          # POR negocio (el actor trae 10 millones por defecto)
        "reviewsSort": "lowestRanking",     # las de menor calificación primero
        "language": "es-419",
        "reviewsOrigin": "google",          # solo reseñas de Google
        "personalData": False,              # sin nombres, fotos ni enlaces de los autores
    }


def review_from_item(item: dict) -> Optional[dict]:
    review_id = item.get("reviewId")
    if not review_id:
        return None
    text = (item.get("text") or item.get("textTranslated") or "").strip()
    return {
        "review_id": review_id, "stars": item.get("stars"), "text": text or None,
        "published_at": item.get("publishedAtDate"), "owner_replied": bool(item.get("responseFromOwnerText")),
    }


@dataclass
class FetchTarget:
    lead_id: str
    maps_url: str
    fid: str
    cid: Optional[str]
    max_reviews: int


@dataclass
class FetchStats:
    runs_total: int = 0
    runs_done: int = 0
    reviews: int = 0
    unmatched: int = 0
    cost_usd: float = 0.0
    errors: list[str] = field(default_factory=list)


def plan_runs(targets: list[FetchTarget], places_per_run: int = PLACES_PER_RUN) -> list[list[FetchTarget]]:
    """Corridas: negocios agrupados por cantidad pedida, de a `places_per_run`."""
    by_size: dict[int, list[FetchTarget]] = defaultdict(list)
    for t in targets:
        by_size[t.max_reviews].append(t)
    return [group[i:i + places_per_run] for _, group in sorted(by_size.items(), reverse=True)
            for i in range(0, len(group), places_per_run)]


def fetch_reviews(
    client: ApifyClient,
    targets: list[FetchTarget],
    *,
    max_cost_usd: float,
    on_run: Callable[[dict[str, list[dict]]], None],
    on_progress: Optional[Callable[[FetchStats], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    parallel: int = PARALLEL_RUNS,
) -> FetchStats:
    """Corre el actor para todos los negocios. `on_run` recibe las reseñas de cada corrida apenas termina
    ({lead_id: [reseña, ...]}) para guardarlas enseguida: lo pagado no se pierde aunque algo falle después.

    `max_cost_usd` es el tope total confirmado por el usuario; se reparte entre corridas según lo que pide cada una."""
    runs = plan_runs(targets)
    stats = FetchStats(runs_total=len(runs))
    if not runs:
        return stats
    lock = threading.Lock()
    estimates = [estimate_cost(len(run) * run[0].max_reviews, 1) for run in runs]
    total_estimate = sum(estimates)

    def one(run: list[FetchTarget], estimate: float) -> None:
        if should_stop and should_stop():
            return
        by_fid = {t.fid: t.lead_id for t in run}
        by_cid = {t.cid: t.lead_id for t in run if t.cid}
        cap = round(max_cost_usd * estimate / total_estimate, 4)
        try:
            result = client.run_actor(REVIEWS_ACTOR, run_input([t.maps_url for t in run], run[0].max_reviews),
                                      max_cost_usd=cap)
        except ApifyError as exc:
            log.warning("Apify: corrida de %d negocios falló: %s", len(run), exc)
            with lock:
                stats.errors.append(str(exc))
                stats.runs_done += 1
            if on_progress:
                on_progress(stats)
            return
        found: dict[str, list[dict]] = defaultdict(list)
        unmatched = 0
        for item in result.items:
            lead_id = by_fid.get((item.get("fid") or "").lower()) or by_cid.get(str(item.get("cid") or ""))
            review = review_from_item(item)
            if lead_id is None or review is None:
                unmatched += 1
                continue
            found[lead_id].append(review)
        on_run(dict(found))
        with lock:
            stats.runs_done += 1
            stats.reviews += sum(len(v) for v in found.values())
            stats.unmatched += unmatched
            stats.cost_usd = round(stats.cost_usd + (result.cost_usd or estimate), 4)
        log.info("Apify: corrida %s · %d reseñas de %d negocios · USD %s", result.run_id,
                 sum(len(v) for v in found.values()), len(found), result.cost_usd)
        if on_progress:
            on_progress(stats)

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        for future in [pool.submit(one, run, est) for run, est in zip(runs, estimates)]:
            future.result()
    return stats
