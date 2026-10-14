"""Informe de problemas del sector a partir de los problemas detectados en las reseñas.

Mide dos cosas distintas que no hay que confundir:
- amplitud: cuántos negocios del rubro sufren el problema (un problema "del sector");
- frecuencia: en cuántas reseñas aparece (puede venir casi todo de un solo negocio).

Por eso cada problema lleva su alcance: "sector" (lo sufre una buena parte de los negocios), "varios",
"concentrado" (la mayoría de las quejas son de un negocio) o "un negocio". Las reseñas analizadas son las
negativas (1 a 3★): los porcentajes son sobre ellas, no sobre todas las reseñas.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from gmaps_scraper.deep.taxonomy import THEME_BY_CODE

RECENT_DAYS = 365
MIN_REVIEWS = 2               # un problema necesita al menos estas reseñas para listarse (filtra casos sueltos)
SECTOR_SHARE = 0.3            # "sector": lo sufre al menos este share de los negocios analizados
CONCENTRATED_SHARE = 0.6      # "concentrado": un solo negocio aporta este share de las reseñas
QUOTES = 3
VARIANTS = 5


def _date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _share(n: int, d: int) -> Optional[float]:
    return round(n / d, 4) if d else None


def _scope(n_businesses: int, share_businesses: float, top_share: float, reviews: int) -> str:
    if n_businesses <= 1:
        return "un negocio"
    if top_share >= CONCENTRATED_SHARE and reviews >= 3:
        return "concentrado"
    if share_businesses >= SECTOR_SHARE:
        return "sector"
    return "varios"


def _quote(p: dict) -> dict:
    d = _date(p.get("published_at"))
    return {"text": p["quote"], "business": p["business"], "stars": p.get("stars"), "gravity": p["gravity"],
            "date": d.date().isoformat() if d else None, "review_id": p["review_id"]}


def pick_quotes(rows: list[dict], limit: int = QUOTES) -> list[dict]:
    """Citas para mostrar: de negocios distintos primero, las más graves y recientes."""
    ranked = sorted((r for r in rows if r.get("quote")),
                    key=lambda r: (r["gravity"], r.get("published_at") or ""), reverse=True)
    chosen, seen_business, seen_review = [], set(), set()
    for pass_ in (0, 1):  # primero uno por negocio; si faltan, se completa con lo que haya
        for r in ranked:
            if len(chosen) >= limit:
                break
            if r["review_id"] in seen_review or (pass_ == 0 and r["lead_id"] in seen_business):
                continue
            chosen.append(_quote(r))
            seen_business.add(r["lead_id"])
            seen_review.add(r["review_id"])
    return chosen


def build_report(
    sector: str,
    businesses: list[dict],
    reviews: list[dict],
    problems: list[dict],
    *,
    now: Optional[datetime] = None,
) -> dict:
    """`reviews`: reseñas analizadas (con o sin problemas). `problems`: problemas con su `group` (ver merge)."""
    now = now or datetime.now(timezone.utc)
    recent_from = now - timedelta(days=RECENT_DAYS)
    names = {b["lead_id"]: b["name"] for b in businesses}
    reviews_by_business = Counter(r["lead_id"] for r in reviews)
    n_reviews, n_businesses = len(reviews), len(reviews_by_business)
    dates = [d for d in (_date(r.get("published_at")) for r in reviews) if d]

    # una fila por (reseña, grupo): dos etiquetas de la misma reseña que caen en el mismo grupo cuentan una vez
    per_group: dict[tuple[int, str], dict[str, dict]] = defaultdict(dict)
    for p in problems:
        bucket = per_group[(p["theme"], p["group"])]
        current = bucket.get(p["review_id"])
        if current is None or p["gravity"] > current["gravity"]:
            bucket[p["review_id"]] = p

    labels_by_group: dict[tuple[int, str], Counter] = defaultdict(Counter)
    for p in problems:
        labels_by_group[(p["theme"], p["group"])][p["label"]] += 1

    items, singles = [], Counter()
    for (theme, group), by_review in per_group.items():
        rows = list(by_review.values())
        if len(rows) < MIN_REVIEWS:
            singles[theme] += 1
            continue
        per_business = Counter(r["lead_id"] for r in rows)
        top_id, top_n = per_business.most_common(1)[0]
        share_businesses = len(per_business) / n_businesses if n_businesses else 0.0
        last = max((d for d in (_date(r.get("published_at")) for r in rows) if d), default=None)
        items.append({
            "theme": THEME_BY_CODE[theme].key, "theme_title": THEME_BY_CODE[theme].title, "problem": group,
            "reviews": len(rows), "share_reviews": _share(len(rows), n_reviews),
            "businesses": len(per_business), "share_businesses": round(share_businesses, 4),
            "scope": _scope(len(per_business), share_businesses, top_n / len(rows), len(rows)),
            "top_business": {"name": names.get(top_id, top_id), "share": round(top_n / len(rows), 4)},
            "gravity_avg": round(sum(r["gravity"] for r in rows) / len(rows), 2),
            "severe": sum(1 for r in rows if r["gravity"] >= 3),
            "recent": sum(1 for r in rows if (d := _date(r.get("published_at"))) and d >= recent_from),
            "last_seen": last.date().isoformat() if last else None,
            "variants": [label for label, _ in labels_by_group[(theme, group)].most_common() if label != group][:VARIANTS],
            "quotes": pick_quotes(rows),
        })
    # amplitud primero; los empates se ordenan siempre igual (el orden de guardado depende de los hilos)
    items.sort(key=lambda i: (-i["businesses"], -i["reviews"], -i["severe"], -i["gravity_avg"], i["theme"], i["problem"]))

    themes = []
    for theme in sorted({p["theme"] for p in problems}):
        rows = [p for p in problems if p["theme"] == theme]
        theme_reviews = {p["review_id"] for p in rows}
        theme_businesses = {p["lead_id"] for p in rows}
        themes.append({
            "theme": THEME_BY_CODE[theme].key, "title": THEME_BY_CODE[theme].title,
            "reviews": len(theme_reviews), "share_reviews": _share(len(theme_reviews), n_reviews),
            "businesses": len(theme_businesses), "share_businesses": _share(len(theme_businesses), n_businesses),
            "severe_share": _share(sum(1 for p in rows if p["gravity"] >= 3), len(rows)),
            "problems": [i["problem"] for i in items if i["theme"] == THEME_BY_CODE[theme].key],
            "single_mentions": singles[theme],
        })
    themes.sort(key=lambda t: (t["reviews"], t["businesses"]), reverse=True)

    with_problems = {p["review_id"] for p in problems}
    by_business: dict[str, list[dict]] = defaultdict(list)
    for p in problems:
        by_business[p["lead_id"]].append(p)
    stars_by_business = {b["lead_id"]: b.get("stars") or {} for b in businesses}
    per_business_rows = []
    for lead_id, n in reviews_by_business.most_common():
        mine = by_business.get(lead_id, [])
        groups = Counter((t, g) for _, t, g in {(p["review_id"], p["theme"], p["group"]) for p in mine})
        theme_counts = Counter(THEME_BY_CODE[p["theme"]].key for p in mine)
        reviewed = {p["review_id"] for p in mine}
        stars = stars_by_business.get(lead_id, {})
        total = sum(stars.values())
        per_business_rows.append({
            "lead_id": lead_id, "name": names.get(lead_id, lead_id), "reviews": n,
            "with_problems": len(reviewed), "share_with_problems": _share(len(reviewed), n),
            "negative_ratio": _share(stars.get(1, 0) + stars.get(2, 0), total),
            "top_problems": [g for (_, g), _ in groups.most_common(3)],
            "themes": dict(theme_counts.most_common()),
        })

    return {
        "sector": sector,
        "generated_at": now.isoformat(timespec="seconds"),
        "coverage": {
            "businesses": n_businesses, "reviews": n_reviews,
            "reviews_with_problems": len(with_problems & {r["review_id"] for r in reviews}),
            "problems": len(problems), "groups": len(per_group),
            "from": min(dates).date().isoformat() if dates else None,
            "to": max(dates).date().isoformat() if dates else None,
            "recent_reviews": sum(1 for d in dates if d >= recent_from),
        },
        "themes": themes,
        "problems": items,
        "businesses": per_business_rows,
    }


def problem_detail(problems: list[dict], theme_key: str, group: str) -> list[dict]:
    """Todas las citas de un problema (para ver la evidencia completa), las más recientes primero."""
    rows = [p for p in problems if THEME_BY_CODE[p["theme"]].key == theme_key and p["group"] == group and p.get("quote")]
    rows.sort(key=lambda r: r.get("published_at") or "", reverse=True)
    return [{**_quote(r), "label": r["label"]} for r in rows]
