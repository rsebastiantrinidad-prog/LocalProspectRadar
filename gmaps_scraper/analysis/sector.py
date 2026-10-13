"""Análisis básico del sector: qué tan digitalizados están los negocios de una zona y qué se quejan.

Trabaja sobre las filas de una o varias búsquedas (cada una con su `reputation`, si se la leyó) y
no usa IA ni servicios externos. El análisis profundo, con reseñas completas, es otro módulo.

Las proporciones van como fracciones de 0 a 1 (0.37 = 37%).
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Iterable, Optional

WEB_TYPES = ("none", "social_media", "aggregator", "custom_domain")
NO_OWN_SITE = ("none", "social_media", "aggregator")
EPSILON = 0.05  # suaviza el cociente cuando un tema no aparece en el grupo de comparación


def _share(n: int, d: int) -> Optional[float]:
    return round(n / d, 4) if d else None


def _mean(values: Iterable[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def _neg(row: dict) -> Optional[float]:
    rep = row.get("reputation")
    return rep["negative_ratio"] if rep and rep.get("total") else None


def _topics(row: dict) -> dict[str, tuple[str, int]]:
    """Temas del negocio como {clave en minúsculas: (texto original, cantidad)}."""
    rep = row.get("reputation") or {}
    return {t["topic"].strip().lower(): (t["topic"].strip(), t["count"]) for t in rep.get("topics", [])}


def _brief(row: dict) -> dict:
    rep = row.get("reputation") or {}
    return {
        "id": row["id"], "name": row["name"], "category": row["query_category"], "lead_score": row["lead_score"],
        "website_type": row["website_type"], "negative_ratio": _neg(row), "positive_ratio": rep.get("positive_ratio"),
        "reviews": rep.get("total") or row.get("reviews_count") or 0, "phone": row.get("phone"),
    }


def _top_topics(rows: list[dict], limit: int) -> list[dict]:
    businesses: dict[str, int] = defaultdict(int)
    mentions: dict[str, int] = defaultdict(int)
    label: dict[str, str] = {}
    for row in rows:
        for key, (text, count) in _topics(row).items():
            businesses[key] += 1
            mentions[key] += count
            label.setdefault(key, text)
    ranked = sorted(businesses, key=lambda k: (businesses[k], mentions[k]), reverse=True)
    return [{"topic": label[k], "businesses": businesses[k], "mentions": mentions[k]} for k in ranked[:limit]]


def _pain_candidates(rows: list[dict], high: float, low: float, min_reviews: int, min_group: int) -> dict:
    """Temas que aparecen mucho más en los negocios con muchas quejas que en los que casi no tienen.

    No lee texto: compara qué temas (los que Google extrae de TODAS las reseñas) se concentran en los
    negocios con más quejas. Un tema con cociente alto es un buen candidato a "dolor del sector".
    """
    scored = [(r, _neg(r)) for r in rows if _neg(r) is not None and (r["reputation"]["total"] >= min_reviews)]
    group_high = [r for r, n in scored if n >= high]
    group_low = [r for r, n in scored if n < low]
    info = {"high_threshold": high, "low_threshold": low, "min_reviews": min_reviews,
            "high_group": len(group_high), "low_group": len(group_low)}
    if len(group_high) < min_group or len(group_low) < min_group:
        return {**info, "enough_data": False, "topics": []}

    def presence(group: list[dict]) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for row in group:
            for key in _topics(row):
                counts[key] += 1
        return counts

    in_high, in_low = presence(group_high), presence(group_low)
    labels = {k: v[0] for row in group_high for k, v in _topics(row).items()}
    out = []
    for key, n_high in in_high.items():
        if n_high < 2:
            continue
        share_high = n_high / len(group_high)
        share_low = in_low.get(key, 0) / len(group_low)
        out.append({
            "topic": labels[key], "businesses_high": n_high,
            "share_high": round(share_high, 4), "share_low": round(share_low, 4),
            "lift": round((share_high + EPSILON) / (share_low + EPSILON), 2),
        })
    out.sort(key=lambda t: (t["lift"], t["businesses_high"]), reverse=True)
    return {**info, "enough_data": True, "topics": [t for t in out if t["lift"] >= 2][:15]}


def analyze_sector(
    rows: list[dict],
    *,
    high_complaint: float = 0.25,
    low_complaint: float = 0.10,
    min_reviews: int = 30,
    min_group: int = 3,
    hot_score: int = 80,
) -> dict:
    n = len(rows)
    web = {t: sum(1 for r in rows if r["website_type"] == t) for t in WEB_TYPES}
    no_own = sum(web[t] for t in NO_OWN_SITE)

    ratings = [r["rating"] for r in rows if r.get("rating") is not None]
    reviews = [r.get("reviews_count") or 0 for r in rows]

    with_rep = [r for r in rows if _neg(r) is not None]
    pooled_neg_num = sum(r["reputation"]["stars"].get("1", 0) + r["reputation"]["stars"].get("2", 0) for r in with_rep)
    pooled_total = sum(r["reputation"]["total"] for r in with_rep)
    complaining = sorted(
        (r for r in with_rep if r["reputation"]["total"] >= min_reviews and _neg(r) >= high_complaint),
        key=_neg, reverse=True,
    )

    by_category = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        grouped[r["query_category"].strip().lower()].append(r)
    for _, group in sorted(grouped.items(), key=lambda kv: len(kv[1]), reverse=True):
        no_site = sum(1 for r in group if r["website_type"] in NO_OWN_SITE)
        by_category.append({
            "category": group[0]["query_category"], "businesses": len(group),
            "no_own_site_share": _share(no_site, len(group)),
            "avg_rating": _mean(r.get("rating") for r in group),
            "avg_negative_ratio": _mean(_neg(r) for r in group if r.get("reputation") and r["reputation"]["total"] >= 10),
            "avg_lead_score": _mean(r["lead_score"] for r in group),
            "hot": sum(1 for r in group if r["lead_score"] >= hot_score),
            "top_topics": _top_topics(group, 5),
        })

    top_prospects = sorted(rows, key=lambda r: (r["lead_score"], _neg(r) or 0, r.get("reviews_count") or 0), reverse=True)[:10]

    return {
        "businesses": n,
        "web": {
            **{t: {"count": web[t], "share": _share(web[t], n)} for t in WEB_TYPES},
            "no_own_site": {"count": no_own, "share": _share(no_own, n)},
        },
        "rating": {
            "avg": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "avg_reviews": round(sum(reviews) / n, 1) if n else None,
            "median_reviews": statistics.median(reviews) if reviews else None,
        },
        "reputation": {
            "analyzed": len(with_rep), "coverage": _share(len(with_rep), n),
            "avg_negative_ratio": _mean(_neg(r) for r in with_rep if r["reputation"]["total"] >= 10),
            "avg_positive_ratio": _mean(r["reputation"]["positive_ratio"] for r in with_rep if r["reputation"]["total"] >= 10),
            "pooled_negative_ratio": _share(pooled_neg_num, pooled_total),
            "high_complaint": {
                "threshold": high_complaint, "min_reviews": min_reviews, "count": len(complaining),
                "businesses": [_brief(r) for r in complaining[:10]],
            },
        },
        "opportunities": {
            "hot": sum(1 for r in rows if r["lead_score"] >= hot_score),
            "no_own_site_with_complaints": sum(
                1 for r in with_rep if r["website_type"] in NO_OWN_SITE and _neg(r) >= 0.20 and r["reputation"]["total"] >= 10
            ),
            "reachable_by_phone": sum(1 for r in rows if r.get("phone")),
        },
        "by_category": by_category,
        "topics": _top_topics(rows, 15),
        "pain_candidates": _pain_candidates(rows, high_complaint, low_complaint, min_reviews, min_group),
        "top_prospects": [_brief(r) for r in top_prospects],
    }
