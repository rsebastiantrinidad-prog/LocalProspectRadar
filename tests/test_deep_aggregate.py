from datetime import datetime, timezone

from gmaps_scraper.deep.aggregate import _scope, build_report, pick_quotes, problem_detail

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
BUSINESSES = [{"lead_id": b, "name": f"Negocio {b}", "stars": {1: 5, 2: 5, 3: 0, 4: 0, 5: 10}} for b in "ABCD"]


def review(rid, lead, date="2026-06-01T10:00:00Z", stars=1):
    return {"review_id": rid, "lead_id": lead, "stars": stars, "published_at": date, "business": f"Negocio {lead}"}


def problem(rid, lead, theme, group, label=None, gravity=2, date="2026-06-01T10:00:00Z"):
    return {**review(rid, lead, date), "theme": theme, "group": group, "label": label or group, "gravity": gravity,
            "quote": f"cita de {rid}"}


def sample():
    reviews = [review(f"{b}{i}", b) for b in "ABCD" for i in range(5)]
    problems = [
        # espera: en 3 de 4 negocios -> problema del sector
        problem("A0", "A", 2, "espera larga", "demora de horas"), problem("B0", "B", 2, "espera larga"),
        problem("C0", "C", 2, "espera larga", gravity=3), problem("C1", "C", 2, "espera larga", date="2024-01-01T00:00:00Z"),
        # cobro: 4 reseñas de A y 1 de B -> concentrado
        *[problem(f"A{i}", "A", 4, "cobro sorpresa") for i in range(1, 5)], problem("B1", "B", 4, "cobro sorpresa"),
        # higiene: 2 reseñas, ambas de D -> un negocio
        problem("D0", "D", 8, "baño sucio"), problem("D1", "D", 8, "baño sucio"),
        # trato: 1 reseña de B y 1 de D -> 2 de 4 negocios también es del sector
        problem("B2", "B", 1, "grito al cliente"), problem("D2", "D", 1, "grito al cliente"),
        # caso suelto: no se lista
        problem("D3", "D", 3, "cierre sin aviso"),
        # la misma reseña con dos etiquetas del mismo grupo cuenta una vez
        problem("B0", "B", 2, "espera larga", "espera eterna"),
    ]
    return reviews, problems


def test_report_separates_sector_wide_problems_from_concentrated_ones():
    reviews, problems = sample()
    report = build_report("veterinarias", BUSINESSES, reviews, problems, now=NOW)
    by_name = {p["problem"]: p for p in report["problems"]}

    espera = by_name["espera larga"]
    assert espera["reviews"] == 4 and espera["businesses"] == 3 and espera["share_businesses"] == 0.75
    assert espera["scope"] == "sector" and espera["severe"] == 1 and espera["recent"] == 3
    assert espera["last_seen"] == "2026-06-01" and set(espera["variants"]) == {"demora de horas", "espera eterna"}

    cobro = by_name["cobro sorpresa"]
    assert cobro["scope"] == "concentrado" and cobro["top_business"] == {"name": "Negocio A", "share": 0.8}
    assert by_name["baño sucio"]["scope"] == "un negocio"
    assert by_name["grito al cliente"]["scope"] == "sector", "2 de 4 negocios supera el 30%"
    assert "cierre sin aviso" not in by_name, "un caso suelto no se lista como problema"

    assert [p["problem"] for p in report["problems"]][0] == "espera larga", "primero lo que afecta a más negocios"
    themes = {t["theme"]: t for t in report["themes"]}
    assert themes["organizacion"]["single_mentions"] == 1 and themes["espera"]["problems"] == ["espera larga"]

    cov = report["coverage"]
    assert cov["businesses"] == 4 and cov["reviews"] == 20 and cov["reviews_with_problems"] == 14
    a = next(b for b in report["businesses"] if b["lead_id"] == "A")
    assert a["with_problems"] == 5 and a["top_problems"][0] == "cobro sorpresa" and a["negative_ratio"] == 0.5


def test_ties_are_ordered_the_same_way_regardless_of_input_order():
    reviews, problems = sample()
    first = [p["problem"] for p in build_report("x", BUSINESSES, reviews, problems, now=NOW)["problems"]]
    again = [p["problem"] for p in build_report("x", BUSINESSES, reviews, list(reversed(problems)), now=NOW)["problems"]]
    assert first == again


def test_quotes_come_from_different_businesses_first():
    _, problems = sample()
    cobro = [p for p in problems if p["group"] == "cobro sorpresa"]
    quotes = pick_quotes(cobro, limit=3)
    assert {q["business"] for q in quotes[:2]} == {"Negocio A", "Negocio B"} and len(quotes) == 3


def test_problem_detail_lists_every_quote_most_recent_first():
    _, problems = sample()
    detail = problem_detail(problems, "espera", "espera larga")
    assert len(detail) == 5 and detail[-1]["date"] == "2024-01-01"
    assert {d["label"] for d in detail} == {"espera larga", "demora de horas", "espera eterna"}


def test_scope_thresholds():
    assert _scope(1, 0.1, 1.0, 9) == "un negocio"
    assert _scope(3, 0.5, 0.7, 10) == "concentrado"
    assert _scope(3, 0.5, 0.7, 2) == "sector", "con pocas reseñas no se puede hablar de concentración"
    assert _scope(2, 0.2, 0.5, 4) == "varios"
