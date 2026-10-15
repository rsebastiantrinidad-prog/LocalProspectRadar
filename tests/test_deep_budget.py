"""Cupo diario de Groq: la cuenta propia de lo que queda, para avisar antes de gastar en Apify."""
from datetime import datetime, timezone

import pytest

from gmaps_scraper.deep.budget import DAY_S, DEFAULT_PER_REVIEW, GroqBudget, reviews_upper_bound
from gmaps_scraper.deep.classifier import TokenLimiter, call_with_limits
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.llm.client import ChatResult

T0 = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc).timestamp()


class Clock:
    def __init__(self, t: float = T0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def store(tmp_path):
    return DeepStore(tmp_path / "deep.db")


def test_the_daily_quota_refills_little_by_little(store):
    clock = Clock()
    budget = GroqBudget(store, clock=clock)
    assert budget.available() == {"daily_limit": 200_000, "available": 200_000, "per_hour": 8333, "calibrated": False}
    budget.record_usage(150_000, reviews=500)
    assert budget.available()["available"] == 50_000
    clock.t += 3 * 3600                       # 3 horas: ~25.000 tokens más
    assert budget.available()["available"] == pytest.approx(75_000, abs=5)
    clock.t += DAY_S                          # en un día se llena, y no pasa del límite
    assert budget.available()["available"] == 200_000


def test_groqs_own_figure_calibrates_the_count(store):
    clock = Clock()
    budget = GroqBudget(store, clock=clock)
    budget.record_usage(10_000, reviews=30)    # la cuenta propia cree que queda mucho...
    budget.record_limit(used=199_000, limit=250_000)  # ...pero Groq dice otra cosa (y su cupo es otro)
    state = budget.available()
    assert state["calibrated"] and state["daily_limit"] == 250_000 and state["available"] == 51_000
    clock.t += 60
    budget.record_usage(20_000, reviews=60)
    clock.t += 3600
    assert budget.available()["available"] == pytest.approx(51_000 - 20_000 + 250_000 / DAY_S * 3660, abs=5)
    budget.record_limit(used=None, limit=None)  # un corte sin cifras no cambia nada
    assert budget.daily_limit() == 250_000


def test_tokens_per_review_are_measured_once_there_is_enough_history(store):
    clock = Clock()
    budget = GroqBudget(store, clock=clock)
    assert budget.tokens_per_review() == DEFAULT_PER_REVIEW
    budget.record_usage(4_500, reviews=15)
    assert budget.tokens_per_review() == DEFAULT_PER_REVIEW, "con pocas reseñas no alcanza para medir"
    for _ in range(4):
        budget.record_usage(4_500, reviews=15)
    budget.record_usage(1_500)                 # la unificación de etiquetas también gasta
    assert budget.tokens_per_review() == round(24_000 / 75)


def test_plan_says_whether_an_analysis_fits_today_and_how_to_shrink_it(store):
    clock = Clock()
    budget = GroqBudget(store, clock=clock)
    budget.record_usage(200_000 - 29_000, reviews=0)  # quedan 29.000 tokens = 100 reseñas a 290
    reviews = reviews_upper_bound(25, 30, 0.9)
    plan = budget.plan(reviews, 25, 30, 0.9)
    assert reviews == 675 and plan["tokens_needed"] == 675 * 290 and plan["reviews_now"] == 100
    assert not plan["fits"]
    assert plan["suggest"] == {"max_businesses": 3, "reviews_per_business": None}, "100 reseñas: 3 negocios de 30"
    assert plan["extra_s"] == round((675 * 290 - 29_000) / (200_000 / DAY_S)), "si arranca igual, lo que falta va al ritmo de la recarga"
    assert plan["wait_s"] == plan["extra_s"], "o esperar a tener todo junto (entra en un día de cupo)"

    small = budget.plan(reviews_upper_bound(4, 25, 0.9), 4, 25, 0.9)
    assert small["fits"] and small["suggest"] is None and small["wait_s"] == 0

    huge = budget.plan(reviews_upper_bound(100, 30, 0.9), 100, 30, 0.9)
    assert huge["wait_s"] is None, "más de un día de cupo: no hay espera que alcance"
    assert huge["suggest"]["max_businesses"] == 3 and huge["suggest"]["reviews_per_business"] is None

    fewer = budget.plan(reviews_upper_bound(5, 30, 0.9), 5, 30, 0.9)
    assert fewer["suggest"] == {"max_businesses": 3, "reviews_per_business": 20}, "o menos reseñas por negocio"


def test_recent_history_is_rebuilt_from_what_was_already_classified(store, tmp_path):
    store.upsert_business("b1", "Negocio", "veterinarias")
    store.add_reviews("b1", [{"review_id": f"r{i}", "stars": 1, "text": "mal"} for i in range(10)])
    store.save_analyses("v", "m", [(f"r{i}", []) for i in range(10)])
    budget = GroqBudget(store)                 # reloj real: lo recién clasificado está dentro de las 48 h
    assert budget.available()["available"] == pytest.approx(200_000 - 10 * DEFAULT_PER_REVIEW, abs=150)  # agrupado por minuto: hasta un minuto de recarga
    again = GroqBudget(store)                  # solo la primera vez: no se duplica
    assert again.available()["available"] == pytest.approx(budget.available()["available"], abs=50)


class Chat:
    def chat(self, messages, json_mode=False, max_tokens=0, extra=None, **_):
        return ChatResult(content="", parsed={"r": []}, model="m", latency_s=0, prompt_tokens=2_500, completion_tokens=700,
                          cached_tokens=1_500)


def test_each_call_counts_what_groq_discounts_prompt_plus_requested_output():
    seen = []
    call_with_limits(Chat(), TokenLimiter(250_000), [{"role": "user", "content": "x"}], 1_775, on_usage=seen.append)
    assert seen == [2_500 + 1_775], "Groq descuenta el máximo de respuesta pedido, no solo lo usado"
