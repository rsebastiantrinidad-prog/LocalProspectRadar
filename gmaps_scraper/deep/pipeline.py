"""Análisis profundo del sector: de un rubro y una zona a un informe de problemas con citas.

0. Relevamiento (gratis): el buscador de Maps junta negocios del rubro en la zona, con su histograma de
   estrellas, en una base aparte (no se mezcla con las búsquedas de prospectos).
1. Plan: lista corta de negocios con más reseñas negativas según su histograma, cuántas reseñas hay que
   comprar a Apify (las ya guardadas no se vuelven a pagar) y costo, ajustado al gasto máximo confirmado.
2. Descarga: Apify, con el tope de gasto que confirmó el usuario. Cada corrida se guarda apenas termina.
3. Clasificación: solo las reseñas que todavía no se analizaron con esta versión del prompt. Cada lote se
   guarda apenas termina: detener o una caída no pierde lo ya hecho.
4. Unificación de etiquetas por rubro (incremental) e informe.
"""
from __future__ import annotations

import logging
import math
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from gmaps_scraper.config import DEEP_DB_PATH, RUNS_DIR
from gmaps_scraper.deep.aggregate import build_report
from gmaps_scraper.deep.budget import GroqBudget, reviews_upper_bound
from gmaps_scraper.deep.classifier import QUOTA, Cancelled, Classifier, RateLimitHit, ReviewJob, TokenLimiter
from gmaps_scraper.deep.discover import discover, estimate_minutes, search_points
from gmaps_scraper.deep.fetch import (
    PLACES_PER_RUN, FetchStats, FetchTarget, estimate_cost, fetch_reviews, place_ids, plan_runs,
)
from gmaps_scraper.deep.merge import LabelMerger, apply_groups
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.deep.taxonomy import PROMPT_VERSION
from gmaps_scraper.llm.client import ChatClient, LLMError, groq_client
from gmaps_scraper.proc import CommandBuilder, default_command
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


@dataclass
class SectorRequest:
    """Qué analizar: un rubro alrededor de un punto, y cuántos casos."""
    category: str
    lat: float
    lon: float
    radius_km: float = 3.0
    discover_limit: int = 60         # negocios a relevar en Maps (gratis)
    params: DeepParams = field(default_factory=DeepParams)


def estimate_sector(request: SectorRequest, tpm: int = DEFAULT_TPM, budget: Optional[GroqBudget] = None) -> dict:
    """Topes antes de empezar: como todavía no se sabe cuántas reseñas negativas tiene cada negocio, el
    costo es el máximo posible (cada negocio con todas las reseñas pedidas). El real casi siempre es menor."""
    p = request.params
    max_reviews = p.max_businesses * p.reviews_per_business
    runs = math.ceil(p.max_businesses / PLACES_PER_RUN)
    points = search_points(request.lat, request.lon, request.radius_km)
    tokens = math.ceil(max_reviews * TEXT_SHARE) * TOKENS_PER_REVIEW
    discovery = estimate_minutes(points, request.discover_limit)
    analysis = round(runs * FETCH_MINUTES_PER_RUN / 3 + tokens / (tpm * 0.9), 1)
    max_cost = estimate_cost(max_reviews, runs)
    return {
        "search_points": points,
        "max_reviews": max_reviews,
        "max_cost_usd": max_cost,
        "suggested_max_cost_usd": math.ceil(max_cost * 100) / 100,
        "minutes": {"discover": discovery, "analysis": analysis, "total": round(discovery + analysis, 1)},
        "groq_tpm": tpm,
        # ¿entra en el cupo diario de Groq? Si no, lo que se pague en Apify queda esperando para leerse
        **({"groq": budget.plan(reviews_upper_bound(p.max_businesses, p.reviews_per_business, TEXT_SHARE),
                                p.max_businesses, p.reviews_per_business, TEXT_SHARE)} if budget else {}),
    }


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
        sector_db: Path = DEEP_DB_PATH.parent / "sector.db",
        runs_dir: Path = RUNS_DIR,
        command_builder: CommandBuilder = default_command,
        budget: Optional[GroqBudget] = None,
    ) -> None:
        self.store = store
        self.budget = budget or GroqBudget(store)  # la cuenta del cupo diario de Groq
        self.apify_factory, self.chat_factory = apify_factory, chat_factory
        self.workers, self.tpm = workers, tpm
        self.sector_db, self.runs_dir, self.command_builder = Path(sector_db), Path(runs_dir), command_builder
        self.discovering = False  # el buscador de Maps está corriendo (uno por vez en toda la app)

    def plan(self, rows: list[dict], sector: str, params: DeepParams) -> dict:
        return plan_deep(rows, sector, params, self.store, self.tpm)

    def fit_plan(self, rows: list[dict], sector: str, params: DeepParams, max_cost_usd: float) -> dict:
        """El plan más grande que entra en el gasto máximo: si no alcanza, se dejan afuera los negocios con
        menos reseñas negativas."""
        plan = self.plan(rows, sector, params)
        wanted = len(plan["businesses"])
        while plan["apify_cost_usd"] > max_cost_usd and len(plan["businesses"]) > 1:
            params = replace(params, max_businesses=len(plan["businesses"]) - 1)
            plan = self.plan(rows, sector, params)
        if plan["apify_cost_usd"] > max_cost_usd:
            raise DeepError(f"El gasto máximo (USD {max_cost_usd}) no alcanza ni para las reseñas de un negocio")
        plan["left_out_for_budget"] = wanted - len(plan["businesses"])
        return plan

    def run_sector(
        self,
        run_id: int,
        request: SectorRequest,
        max_cost_usd: float,
        should_stop: Callable[[], bool] = lambda: False,
        should_skip: Callable[[], bool] = lambda: False,
    ) -> dict:
        """Relevamiento + análisis completo. Devuelve el informe (parcial si se detuvo).
        `should_skip`: cortar la clasificación y pasar al informe con lo ya clasificado (sin esperar el cupo de Groq)."""
        progress: dict = {"stage": "discover"}

        def save(**parts) -> None:
            progress.update(parts)
            self.store.update_run(run_id, progress=progress)

        save(discover={"found": 0, "limit": request.discover_limit, "search": {"current": 0, "total": 0}})
        self.discovering = True
        try:
            found = discover(
                self.sector_db, self.runs_dir, request.category, request.lat, request.lon, request.radius_km,
                request.discover_limit, command_builder=self.command_builder, should_stop=should_stop,
                on_progress=lambda p: save(discover=p),
            )
        finally:
            self.discovering = False
        plan = self.fit_plan(found.rows, request.category, request.params, max_cost_usd)
        run = self.store.get_run(run_id) or {}
        self.store.update_run(run_id, params={**(run.get("params") or {}),
                                              "lead_ids": [b["lead_id"] for b in plan["businesses"]]})
        report = self.run(run_id, plan, max_cost_usd, should_stop, progress=progress, should_skip=should_skip)
        reasons: dict[str, int] = {}
        for s in plan["skipped"]:
            reasons[s["reason"]] = reasons.get(s["reason"], 0) + 1
        report["discovery"] = {
            "found": len(found.rows),
            "with_reputation": sum(1 for r in found.rows if (r.get("reputation") or {}).get("total")),
            "analyzed": len(plan["businesses"]),
            "left_out_for_budget": plan["left_out_for_budget"],
            "skipped": reasons,
        }
        return report

    def resume_sector(self, run_id: int, should_stop: Callable[[], bool] = lambda: False,
                      should_skip: Callable[[], bool] = lambda: False) -> dict:
        """Retoma un análisis detenido o interrumpido: mismos negocios (no vuelve a relevar en Maps), baja solo las
        reseñas que falten, clasifica las pendientes y arma el informe. Lo ya pagado y lo ya clasificado no se repite."""
        run = self.store.get_run(run_id)
        if run is None:
            raise DeepError(f"No existe el análisis #{run_id}")
        p = run["params"] or {}
        lead_ids = p.get("lead_ids") or []
        if not lead_ids:
            raise DeepError("Este análisis se interrumpió antes de elegir los negocios: volvé a estimar y empezarlo de nuevo")
        businesses = self.store.businesses(lead_ids)
        rows = []
        for b in businesses:
            stars = b["stars"] or {}
            total = b["reviews_total"] or sum(stars.values())
            neg = sum(v for k, v in stars.items() if k <= 2)
            rows.append({"id": b["lead_id"], "name": b["name"], "maps_url": b["maps_url"],
                         "reputation": {"total": total, "stars": stars, "negative_ratio": neg / total if total else None}})
        deep = DeepParams(max_businesses=max(1, len(rows)), reviews_per_business=p.get("reviews_per_business", 30),
                          max_stars=p.get("max_stars", 3), min_negatives=1)
        spent = float(run.get("cost_usd") or 0)
        remaining = max(0.0, float(p.get("max_cost_usd") or 0) - spent)
        plan = self.fit_plan(rows, p.get("sector") or p.get("category", ""), deep, remaining)
        progress = dict(run.get("progress") or {})
        progress.pop("fetch_errors", None)
        previous = (run.get("report") or {}).get("discovery") or {}
        report = self.run(run_id, plan, remaining, should_stop, progress=progress, base_cost=spent, should_skip=should_skip)
        report["discovery"] = {
            "found": previous.get("found") or (progress.get("discover") or {}).get("found") or len(rows),
            "with_reputation": previous.get("with_reputation") or len(rows),
            "analyzed": len(plan["businesses"]),
            "left_out_for_budget": plan["left_out_for_budget"] + (previous.get("left_out_for_budget") or 0),
            "skipped": previous.get("skipped") or {},
        }
        return report

    def run(
        self,
        run_id: int,
        plan: dict,
        max_cost_usd: float,
        should_stop: Callable[[], bool] = lambda: False,
        progress: Optional[dict] = None,
        base_cost: float = 0.0,
        should_skip: Callable[[], bool] = lambda: False,
    ) -> dict:
        """Corre el plan y devuelve el informe (parcial si se detuvo). Guarda el progreso en la corrida.
        `base_cost`: lo ya gastado en Apify por la corrida antes de reanudarla."""
        store, sector = self.store, sector_key(plan["sector"])
        params = DeepParams(**plan["params"])
        lead_ids = [b["lead_id"] for b in plan["businesses"]]
        progress = progress if progress is not None else {}
        progress["stage"] = "fetch"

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
                            "reviews": stats.reviews, "cost_usd": round(base_cost + stats.cost_usd, 5)})
                store.update_run(run_id, cost_usd=base_cost + stats.cost_usd)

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
        # detener y "pasar al informe" cortan la clasificación (también una espera larga de cupo)
        stop_classify = lambda: should_stop() or should_skip()  # noqa: E731
        limiter = TokenLimiter(self.tpm, should_stop=stop_classify)
        classify_stats = None
        if pending:
            chat = self.chat_factory()
            classifier = Classifier(chat, limiter, workers=self.workers)
            model = chat.model or ""
            lock = threading.Lock()  # el progreso lo escriben varios hilos

            def quota_pace(total: int, done: int, quota: dict) -> dict:
                """Con el cupo diario agotado, el ritmo lo pone la recarga del cupo, no la velocidad del modelo."""
                s = classifier.stats
                per_review = s.tokens / s.analyzed if s.analyzed and s.tokens else TOKENS_PER_REVIEW
                limit = quota.get("daily_limit")
                if not limit:
                    return quota
                per_hour = limit / 24 / per_review
                return {**quota, "tokens_per_review": round(per_review), "reviews_per_hour": round(per_hour, 1),
                        "eta_s": round((total - done) / per_hour * 3600)}

            def on_progress(done: int, total: int, s) -> None:
                rate = done / s.elapsed_s * 60 if s.elapsed_s else None
                with lock:
                    quota = (progress.get("classify") or {}).get("quota")  # una vez sin cupo diario, el ritmo es ese
                    save(stage="classify", classify={
                        "done": done, "total": total, "tokens": s.tokens, "elapsed_s": s.elapsed_s,
                        "per_minute": round(rate, 1) if rate else None,
                        "eta_s": round((total - done) / rate * 60) if rate else None,
                        **({"quota": quota_pace(total, done, quota)} if quota else {}),
                    })

            def on_wait(hit: RateLimitHit) -> None:
                if hit.scope != "day" and hit.wait_s < 60:
                    return  # las esperas cortas del cupo por minuto son parte del ritmo normal
                now = datetime.now(timezone.utc)
                until = (now + timedelta(seconds=hit.wait_s)).isoformat(timespec="seconds")
                with lock:
                    current = dict(progress.get("classify") or {})
                    previous = current.get("paused") or {}
                    current["paused"] = {
                        "reason": "daily" if hit.scope == "day" else "minute",
                        "since": previous.get("since") or now.isoformat(timespec="seconds"),
                        "at": now.isoformat(timespec="seconds"),
                        "until": max(until, previous.get("until") or ""),
                    }
                    if hit.scope == "day":
                        self.budget.record_limit(hit.used, hit.limit)
                        quota = {**(current.get("quota") or {})}
                        quota.setdefault("since", now.isoformat(timespec="seconds"))
                        quota["daily_limit"] = hit.limit or quota.get("daily_limit")
                        current["quota"] = quota_pace(current.get("total") or len(pending), current.get("done") or 0, quota)
                    save(stage="classify", classify=current)

            save(stage="classify", classify={"done": 0, "total": len(pending)})
            classifier.classify(
                [ReviewJob(r["review_id"], r["text"]) for r in pending], on_progress=on_progress, should_stop=stop_classify,
                on_batch=lambda done: store.save_analyses(PROMPT_VERSION, model, [(a.review_id, a.problems) for a in done]),
                on_wait=on_wait, on_usage=self.budget.record_usage,
            )
            classify_stats = classifier.stats
            self.tpm = limiter.tpm  # lo que informó la cuenta sirve para estimar la próxima vez

        # 3) unificación de etiquetas (mejor esfuerzo)
        problems = store.problem_rows(PROMPT_VERSION, lead_ids)
        groups = store.label_groups(sector)
        merge_stats = None
        pending_left = len(store.pending_reviews(PROMPT_VERSION, lead_ids, params.max_stars)) if (pending and not should_stop()) else 0
        skip_requested = should_skip() and not should_stop()
        skipped = skip_requested and pending_left > 0
        quota_out = lambda: QUOTA.snapshot() is not None  # noqa: E731
        # "pasar al informe" no espera el cupo tampoco para unificar: si se agota, la unificación queda para cuando se
        # reanude (forzarla dejaría etiquetas sueltas guardadas como grupos para siempre)
        limiter.should_stop = (lambda: should_stop() or quota_out()) if skip_requested else should_stop
        merge_blocked = skip_requested and quota_out()
        if not should_stop() and not merge_blocked and any((p["theme"], p["label"]) not in groups for p in problems):
            if chat is None:
                try:
                    chat = self.chat_factory()
                except LLMError as exc:
                    log.info("Etiquetas sin unificar: %s", exc)
            if chat is not None:
                save(stage="merge")
                merger = LabelMerger(chat, limiter)
                merger.on_usage = self.budget.record_usage
                try:
                    new = merger.merge(sector, problems, groups, should_stop)
                except Cancelled:  # se detuvo o se agotó el cupo a mitad: no se guarda nada, se completa al reanudar
                    new = {}
                    merge_blocked = skip_requested and not should_stop()
                store.save_label_groups(sector, new)
                groups.update(new)
                merge_stats = asdict(merger.stats)

        # 4) informe
        save(stage="report")
        report = build_report(sector, store.businesses(lead_ids), store.analyzed_reviews(PROMPT_VERSION, lead_ids),
                              apply_groups(problems, groups))
        report["run"] = {
            "cost_usd": base_cost + cost, "stopped": should_stop(), "prompt_version": PROMPT_VERSION,
            "model": chat.model if chat else None,
            "classified": classify_stats.analyzed if classify_stats else 0,
            "failed": classify_stats.failed if classify_stats else 0,
            "tokens": classify_stats.tokens if classify_stats else 0,
            "merge": merge_stats,
            # se pasó al informe sin esperar el cupo de Groq: lo que falta se clasifica al reanudar
            "skipped_classification": bool(skipped),
            "pending_reviews": pending_left,
            "merge_pending": bool(merge_blocked),
        }
        return report
