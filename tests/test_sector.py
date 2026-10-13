import pytest

from gmaps_scraper.analysis.sector import analyze_sector


def row(i, category="veterinarias", web="none", score=70, rating=4.0, reviews=100, negative=None, topics=(), phone="351"):
    """Negocio de prueba. `negative` = ratio de quejas; arma un histograma de 100 reseñas coherente."""
    rep = None
    if negative is not None:
        neg = round(negative * 100)
        rep = {
            "stars": {"1": neg, "2": 0, "3": 0, "4": 0, "5": 100 - neg}, "total": 100,
            "negative_ratio": negative, "positive_ratio": round(1 - negative, 4),
            "topics": [{"topic": t, "count": c} for t, c in topics], "reviews": [],
        }
    return {"id": f"b{i}", "name": f"Negocio {i}", "query_category": category, "website_type": web,
            "lead_score": score, "rating": rating, "reviews_count": reviews, "phone": phone, "reputation": rep}


def test_empty_sector():
    out = analyze_sector([])
    assert out["businesses"] == 0
    assert out["web"]["no_own_site"] == {"count": 0, "share": None}
    assert out["reputation"]["analyzed"] == 0 and out["by_category"] == [] and out["top_prospects"] == []
    assert out["pain_candidates"]["enough_data"] is False


def test_web_presence_and_rating_summary():
    rows = [row(1, web="none"), row(2, web="social_media"), row(3, web="aggregator"), row(4, web="custom_domain"),
            row(5, web="none", rating=None, phone=None)]
    out = analyze_sector(rows)
    assert out["businesses"] == 5
    assert out["web"]["none"] == {"count": 2, "share": 0.4}
    assert out["web"]["no_own_site"] == {"count": 4, "share": 0.8}
    assert out["web"]["custom_domain"]["count"] == 1
    assert out["rating"]["avg"] == 4.0  # ignora los negocios sin rating
    assert out["rating"]["median_reviews"] == 100
    assert out["opportunities"]["reachable_by_phone"] == 4


def test_reputation_and_high_complaint_list():
    rows = [row(1, negative=0.45), row(2, negative=0.30), row(3, negative=0.05), row(4), row(5, negative=0.10)]
    rep = analyze_sector(rows)["reputation"]
    assert rep["analyzed"] == 4 and rep["coverage"] == 0.8
    assert rep["avg_negative_ratio"] == pytest.approx((0.45 + 0.30 + 0.05 + 0.10) / 4, abs=1e-4)
    assert rep["pooled_negative_ratio"] == pytest.approx(0.225, abs=1e-4)
    high = rep["high_complaint"]
    assert high["count"] == 2 and [b["name"] for b in high["businesses"]] == ["Negocio 1", "Negocio 2"]
    assert high["businesses"][0]["negative_ratio"] == 0.45


def test_small_review_counts_are_not_flagged_as_high_complaint():
    tiny = row(1, negative=0.5)
    tiny["reputation"]["total"] = 8  # 8 reseñas: un ratio poco confiable
    out = analyze_sector([tiny])
    assert out["reputation"]["high_complaint"]["count"] == 0
    assert out["reputation"]["avg_negative_ratio"] is None  # exige al menos 10 reseñas


def test_by_category_groups_case_insensitively_and_sorts_by_size():
    rows = [row(1, "Veterinarias", web="none", score=90), row(2, "veterinarias", web="custom_domain", score=40),
            row(3, "peluquerias", web="social_media", score=85), row(4, "veterinarias", web="none", score=85)]
    cats = analyze_sector(rows)["by_category"]
    assert [c["category"] for c in cats] == ["Veterinarias", "peluquerias"]
    assert cats[0]["businesses"] == 3 and cats[0]["no_own_site_share"] == pytest.approx(0.6667, abs=1e-4)
    assert cats[0]["hot"] == 2 and cats[0]["avg_lead_score"] == pytest.approx(71.6667, abs=1e-3)
    assert cats[1]["avg_negative_ratio"] is None  # sin reputación leída: no inventa un promedio


def test_topics_ranking_merges_case_and_counts_businesses():
    rows = [row(1, negative=0.1, topics=[("Teléfono", 12), ("precio", 3)]),
            row(2, negative=0.1, topics=[("teléfono", 5)]),
            row(3, negative=0.1, topics=[("precio", 9)])]
    topics = analyze_sector(rows)["topics"]
    by_name = {t["topic"].lower(): t for t in topics}
    assert by_name["teléfono"] == {"topic": "Teléfono", "businesses": 2, "mentions": 17}
    assert by_name["precio"]["businesses"] == 2 and by_name["precio"]["mentions"] == 12


def test_pain_candidates_find_topics_concentrated_in_complaining_businesses():
    high = [row(i, negative=0.40, topics=[("recepcionista", 8), ("turno", 5)] + ([("precio", 2)] if i < 2 else []))
            for i in range(1, 5)]
    low = [row(i, negative=0.03, topics=[("precio", 6), ("limpieza", 4)]) for i in range(10, 14)]
    pain = analyze_sector(high + low)["pain_candidates"]
    assert pain["enough_data"] is True and (pain["high_group"], pain["low_group"]) == (4, 4)
    names = [t["topic"] for t in pain["topics"]]
    assert names[:2] == ["recepcionista", "turno"] or set(names[:2]) == {"recepcionista", "turno"}
    assert "limpieza" not in names  # solo aparece en los negocios sin quejas
    top = pain["topics"][0]
    assert top["share_high"] == 1.0 and top["share_low"] == 0.0 and top["lift"] > 10
    assert "precio" not in names  # aparece en ambos grupos: no discrimina


def test_pain_candidates_need_enough_businesses():
    rows = [row(1, negative=0.4, topics=[("x", 1)]), row(2, negative=0.4, topics=[("x", 1)]), row(3, negative=0.02)]
    pain = analyze_sector(rows)["pain_candidates"]
    assert pain["enough_data"] is False and pain["topics"] == []


def test_top_prospects_and_opportunities():
    rows = [row(1, score=95, negative=0.3), row(2, score=95, negative=0.1), row(3, score=60), row(4, score=85, web="custom_domain")]
    out = analyze_sector(rows)
    assert [p["name"] for p in out["top_prospects"]][:2] == ["Negocio 1", "Negocio 2"]  # empate de score: más quejas primero
    assert out["opportunities"]["hot"] == 3
    assert out["opportunities"]["no_own_site_with_complaints"] == 1
