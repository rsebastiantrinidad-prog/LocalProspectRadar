"""Datos del panel del sector: todo lo capturado en los análisis, junto, para cruzarlo y filtrarlo en el front.

Une tres fuentes por negocio (mismo id):
- deep.db: reseñas negativas analizadas, sus problemas (con la etiqueta unificada) y el histograma;
- sector.db / leads.db: lo que se sabe del negocio por el buscador de Maps (presencia web, rating,
  teléfono, ubicación), para cruzar dolores con oportunidades.

Va compacto (las citas se piden aparte, por problema): el front filtra y agrega todo en el navegador.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable, Optional

from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.deep.taxonomy import PROMPT_VERSION, THEME_BY_CODE, THEMES

MAX_EVIDENCE = 300


def latest_results(sources: Iterable[Path], ids: Iterable[str]) -> dict[str, dict]:
    """Lo último que vio el buscador de Maps de cada negocio: la fila completa de su resultado más reciente.
    Las fuentes van en orden de preferencia; las que no existen se saltean."""
    ids = list(dict.fromkeys(ids))
    info: dict[str, dict] = {}
    for path in sources:
        if not Path(path).exists():
            continue
        conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        try:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows = conn.execute(
                    f"""SELECT *, MAX(rowid) AS _last
                        FROM run_results WHERE id IN ({', '.join('?' for _ in chunk)}) GROUP BY id""", chunk)
                for r in rows:
                    info.setdefault(r["id"], {k: r[k] for k in r.keys() if k not in ("_last", "run_id", "distance_km")})
        except sqlite3.OperationalError:
            pass  # una base sin la tabla todavía
        finally:
            conn.close()
    return info


def _month(value: Optional[str]) -> Optional[str]:
    return value[:7] if value and len(value) >= 7 else None


def dashboard_data(store: DeepStore, sources: Iterable[Path], saved_ids: Iterable[str] = (),
                   version: str = PROMPT_VERSION) -> dict:
    reviews = store.analyzed_reviews(version)
    problems = store.problem_rows(version)
    groups: dict[str, dict[tuple[int, str], str]] = {}

    by_review: dict[str, list] = {}
    for p in problems:
        sector_groups = groups.setdefault(p["sector"], store.label_groups(p["sector"]))
        group = sector_groups.get((p["theme"], p["label"]), p["label"])
        by_review.setdefault(p["review_id"], []).append([THEME_BY_CODE[p["theme"]].key, group, p["gravity"]])

    lead_ids = sorted({r["lead_id"] for r in reviews})
    maps = latest_results(sources, lead_ids)
    fetched = store.last_fetched()
    saved = set(saved_ids)
    analyzed: dict[str, int] = {}
    for r in reviews:
        analyzed[r["lead_id"]] = analyzed.get(r["lead_id"], 0) + 1

    businesses = []
    for b in store.businesses(lead_ids):
        stars = b["stars"]
        total = sum(stars.values())
        m = maps.get(b["lead_id"], {})
        businesses.append({
            "id": b["lead_id"], "name": b["name"], "sector": b["sector"],
            "reviews_total": total or b["reviews_total"],
            "negative_ratio": round((stars.get(1, 0) + stars.get(2, 0)) / total, 4) if total else None,
            "positive_ratio": round((stars.get(4, 0) + stars.get(5, 0)) / total, 4) if total else None,
            "analyzed": analyzed.get(b["lead_id"], 0),
            "website_type": m.get("website_type"), "website": m.get("raw_website"), "rating": m.get("rating"),
            "phone": m.get("phone"), "address": m.get("address"), "category": m.get("detected_category"),
            "lat": m.get("latitude"), "lon": m.get("longitude"), "maps_url": m.get("maps_url") or b["maps_url"],
            # hasta cuándo llegan sus reseñas: el período en curso a esa fecha está incompleto
            "fetched_at": (fetched.get(b["lead_id"]) or "")[:10] or None,
            "saved": b["lead_id"] in saved,
        })

    return {
        "themes": [{"key": t.key, "title": t.title} for t in THEMES],
        "sectors": sorted({b["sector"] for b in businesses}),
        "businesses": businesses,
        # una fila por reseña negativa analizada: [id, negocio, estrellas, mes, respondió el dueño, [[tema, problema, gravedad]]]
        "reviews": [
            [r["review_id"], r["lead_id"], r["stars"], _month(r.get("published_at")), bool(r.get("owner_replied")),
             by_review.get(r["review_id"], [])]
            for r in reviews
        ],
    }


def evidence(store: DeepStore, lead_ids: list[str], theme: Optional[str] = None, problem: Optional[str] = None,
             since: Optional[str] = None, max_stars: int = 3, version: str = PROMPT_VERSION) -> list[dict]:
    """Las citas que respaldan un cruce del panel (negocios filtrados + tema y/o problema), más nuevas primero."""
    wanted = set(lead_ids)
    groups: dict[str, dict[tuple[int, str], str]] = {}
    out = []
    for p in store.problem_rows(version, wanted):
        key = THEME_BY_CODE[p["theme"]].key
        group = groups.setdefault(p["sector"], store.label_groups(p["sector"])).get((p["theme"], p["label"]), p["label"])
        month = _month(p.get("published_at"))
        if (theme and key != theme) or (problem and group != problem) or (since and (not month or month < since)):
            continue
        if not p.get("quote") or (p.get("stars") or 0) > max_stars:
            continue
        out.append({"text": p["quote"], "business": p["business"], "sector": p["sector"], "stars": p.get("stars"),
                    "date": (p.get("published_at") or "")[:10] or None, "theme": key, "problem": group,
                    "label": p["label"], "gravity": p["gravity"], "lead_id": p["lead_id"]})
    out.sort(key=lambda q: q["date"] or "", reverse=True)
    return out[:MAX_EVIDENCE]
