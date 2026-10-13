"""Análisis profundo del sector: de una lista de negocios a un informe de problemas con citas.

1. Plan (gratis): lista corta de negocios con más reseñas negativas según su histograma, cuántas reseñas
   hay que comprar a Apify (las ya guardadas no se vuelven a pagar), costo y tiempo estimados.
2. Descarga: Apify, con el tope de gasto que confirmó el usuario. Cada corrida se guarda apenas termina.
3. Clasificación: solo las reseñas que todavía no se analizaron con esta versión del prompt. Cada lote se
   guarda apenas termina: detener o una caída no pierde lo ya hecho.
4. Unificación de etiquetas por rubro (incremental) e informe.
"""
from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass
from typing import Callable, Optional

from gmaps_scraper.deep.aggregate import build_report
from gmaps_scraper.deep.classifier import Classifier, ReviewJob, TokenLimiter
from gmaps_scraper.deep.fetch import FetchStats, FetchTarget, estimate_cost, fetch_reviews, place_ids, plan_runs
from gmaps_scraper.deep.merge import LabelMerger, apply_groups
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.deep.taxonomy import PROMPT_VERSION
from gmaps_scraper.llm.client import ChatClient, LLMError, groq_client
from gmaps_scraper.providers.apify import ApifyClient, apify_client

log = logging.getLogger(__name__)

TOKENS_PER_REVIEW = 230      # medido con gpt-oss-120b en lotes de 15 (entrada + salida + razonamiento)
TEXT_SHARE = 0.9             # parte de las reseñas descargadas con texto suficiente para analizar
COST_MARGIN = 1.25           # tope de gasto sugerido sobre lo estimado (el real casi siempre es menor)
FETCH_MINUTES_PER_RUN = 0.5
DEFAULT_TPM = 8000           # plan gratuito de Groq; se corrige con lo que informa la cuenta


class DeepError(RuntimeError):
    pass


@dataclass
class DeepParams:
    max_businesses: int = 20         # negocios de la lista corta
    reviews_per_business: int = 30   # tope de reseñas negativas por negocio
    max_stars: int = 3               # qué cuenta como negativa (1 a 3★)
    min_negatives: int = 3           # negocios con menos negativas no aportan al análisis


def sector_key(sector: str) -> str:
    return " ".join(sector.lower().split())


def negatives(reputation: dict, max_stars: int) -> int:
    stars = reputation.get("stars") or {}
    return sum(int(stars.get(str(k), stars.get(k, 0)) or 0) for k in range(1, max_stars + 1))


def plan_deep(rows: list[dict], sector: str, params: DeepParams, store: DeepStore, tpm: int = DEFAULT_TPM) -> dict:
    """Qué negocios entran, qué hay que comprar y cuánto cuesta. No gasta nada."""
    candidates, skipped = [], []
    for row in rows:
        rep = row.get("reputation") or {}
        brief = {"lead_id": row["id"], "name": row["name"]}
        fid, cid = place_ids(row.get("maps_url"))
        if not rep.get("total"):
            skipped.append({**brief, "reason": "sin histograma de reseñas (buscá con reputación)"})
        elif not fid:
            skipped.append({**brief, "reason": "sin id de ficha de Maps"})
        elif (neg := negatives(rep, params.max_stars)) < params.min_negatives:
            skipped.append({**brief, "reason": f"menos de {params.min_negatives} reseñas de 1 a {params.max_stars}★"})
        else:
            candidates.append({**brief, "maps_url": row["maps_url"], "fid": fid, "cid": cid, "negatives": neg,
                               "negative_ratio": rep.get("negative_ratio"), "reviews_total": rep.get("total"),
                               "stars": {int(k): v for k, v in (rep.get("stars") or {}).items()}})
    candidates.sort(key=lambda c: (c["negatives"], c["negative_ratio"] or 0), reverse=True)
    chosen = candidates[: params.max_businesses]
    skipped += [{"lead_id": c["lead_id"], "name": c["name"], "reason": "fuera de la lista corta"}
                for c in candidates[params.max_businesses:]]

    stored = store.review_counts(params.max_stars)
    for c in chosen:
        want = min(c["negatives"], params.reviews_per_business)
        c["stored"] = stored.get(c["lead_id"], 0)
        # Apify no permite saltear las ya guardadas: si faltan, se piden todas (las repetidas no se duplican)
        c["fetch"] = 0 if c["stored"] >= want else want

    targets = [c for c in chosen if c["fetch"]]
    runs = len(plan_runs([FetchTarget(c["lead_id"], c["maps_url"], c["fid"], c["cid"], c["fetch"]) for c in targets]))
    to_fetch = sum(c["fetch"] for c in targets)
    pending = len(store.pending_reviews(PROMPT_VERSION, [c["lead_id"] for c in chosen], params.max_stars))
    to_classify = pending + math.ceil(to_fetch * TEXT_SHARE)
    tokens = to_classify * TOKENS_PER_REVIEW
    cost = estimate_cost(to_fetch, runs)
    return {
        "sector": sector,
        "params": asdict(params),
        "businesses": chosen,
        "skipped": skipped,
        "reviews_to_fetch": to_fetch,
        "apify_runs": runs,
        "apify_cost_usd": cost,
        "suggested_max_cost_usd": round(cost * COST_MARGIN + 0.01, 2) if to_fetch else 0.0,
        "reviews_stored_pending": pending,
        "reviews_to_classify": to_classify,
        "groq_tokens": tokens,
        "groq_tpm": tpm,
        "minutes": round(runs * FETCH_MINUTES_PER_RUN / 3 + tokens / (tpm * 0.9), 1),
        "needs_apify": bool(to_fetch),
        "needs_groq": bool(to_classify),
    }


class DeepAnalysis:
    """Ejecuta un plan. Los clientes se crean al usarlos (las claves salen de `.env`)."""

    def __init__(
        self,
        store: DeepStore,
        apify_factory: Callable[[], ApifyClient] = apify_client,
        chat_factory: Callable[[], ChatClient] = groq_client,
        workers: int = 3,
        tpm: int = DEFAULT_TPM,
    ) -> None:
        self.store = store
        self.apify_factory, self.chat_factory = apify_factory, chat_factory
        self.workers, self.tpm = workers, tpm

    def plan(self, rows: list[dict], sector: str, params: DeepParams) -> dict:
        return plan_deep(rows, sector, params, self.store, self.tpm)

    def run(
        self,
        run_id: int,
        plan: dict,
        max_cost_usd: float,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> dict:
        """Corre el plan y devuelve el informe (parcial si se detuvo). Guarda el progreso en la corrida."""
        store, sector = self.store, sector_key(plan["sector"])
        params = DeepParams(**plan["params"])
        lead_ids = [b["lead_id"] for b in plan["businesses"]]
        progress: dict = {"stage": "fetch"}

        def save(**parts) -> None:
            progress.update(parts)
            store.update_run(run_id, progress=progress)

        for b in plan["businesses"]:
            store.upsert_business(b["lead_id"], b["name"], sector, fid=b["fid"], cid=b["cid"], maps_url=b["maps_url"],
                                  reviews_total=b["reviews_total"], stars=b["stars"])

        # 1) reseñas
        cost = 0.0
        targets = [FetchTarget(b["lead_id"], b["maps_url"], b["fid"], b["cid"], b["fetch"]) for b in plan["businesses"] if b["fetch"]]
        if targets:
            def on_fetch(stats: FetchStats) -> None:
                save(fetch={"runs_done": stats.runs_done, "runs_total": stats.runs_total,
                            "reviews": stats.reviews, "cost_usd": stats.cost_usd})
                store.update_run(run_id, cost_usd=stats.cost_usd)

            stats = fetch_reviews(
                self.apify_factory(), targets, max_cost_usd=max_cost_usd,
                on_run=lambda found: [store.add_reviews(lead_id, reviews) for lead_id, reviews in found.items()],
                on_progress=on_fetch, should_stop=should_stop,
            )
            cost = stats.cost_usd
            on_fetch(stats)
            if stats.errors and stats.runs_done == len(stats.errors):
                raise DeepError(f"Apify no devolvió reseñas: {stats.errors[0]}")
            if stats.errors:
                save(fetch_errors=stats.errors)

        # 2) clasificación
        pending = [] if should_stop() else store.pending_reviews(PROMPT_VERSION, lead_ids, params.max_stars)
        chat: Optional[ChatClient] = None
        limiter = TokenLimiter(self.tpm)
        classify_stats = None
        if pending:
            chat = self.chat_factory()
            classifier = Classifier(chat, limiter, workers=self.workers)
            model = chat.model or ""

            def on_progress(done: int, total: int, s) -> None:
                rate = done / s.elapsed_s * 60 if s.elapsed_s else None
                save(stage="classify", classify={
                    "done": done, "total": total, "tokens": s.tokens, "elapsed_s": s.elapsed_s,
                    "per_minute": round(rate, 1) if rate else None,
                    "eta_s": round((total - done) / rate * 60) if rate else None,
                })

            save(stage="classify", classify={"done": 0, "total": len(pending)})
            classifier.classify(
                [ReviewJob(r["review_id"], r["text"]) for r in pending], on_progress=on_progress, should_stop=should_stop,
                on_batch=lambda done: store.save_analyses(PROMPT_VERSION, model, [(a.review_id, a.problems) for a in done]),
            )
            classify_stats = classifier.stats
            self.tpm = limiter.tpm  # lo que informó la cuenta sirve para estimar la próxima vez

        # 3) unificación de etiquetas (mejor esfuerzo)
        problems = store.problem_rows(PROMPT_VERSION, lead_ids)
        groups = store.label_groups(sector)
        merge_stats = None
        if not should_stop() and any((p["theme"], p["label"]) not in groups for p in problems):
            if chat is None:
                try:
                    chat = self.chat_factory()
                except LLMError as exc:
                    log.info("Etiquetas sin unificar: %s", exc)
            if chat is not None:
                save(stage="merge")
                merger = LabelMerger(chat, limiter)
                new = merger.merge(sector, problems, groups, should_stop)
                store.save_label_groups(sector, new)
                groups.update(new)
                merge_stats = asdict(merger.stats)

        # 4) informe
        save(stage="report")
        report = build_report(sector, store.businesses(lead_ids), store.analyzed_reviews(PROMPT_VERSION, lead_ids),
                              apply_groups(problems, groups))
        report["run"] = {
            "cost_usd": cost, "stopped": should_stop(), "prompt_version": PROMPT_VERSION,
            "model": chat.model if chat else None,
            "classified": classify_stats.analyzed if classify_stats else 0,
            "failed": classify_stats.failed if classify_stats else 0,
            "tokens": classify_stats.tokens if classify_stats else 0,
            "merge": merge_stats,
        }
        return report
