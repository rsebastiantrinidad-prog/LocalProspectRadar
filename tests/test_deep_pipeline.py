import sqlite3

import pytest

from gmaps_scraper.deep.pipeline import DeepAnalysis, DeepError, DeepParams, plan_deep
from gmaps_scraper.deep.store import DeepStore
from tests.deep_fakes import FakeApify, FakeGroq, lead_row, reputation


@pytest.fixture
def store(tmp_path):
    return DeepStore(tmp_path / "deep.db")


def rows():
    return [
        lead_row(1, reputation(20, 5, 5)),     # 30 negativas
        lead_row(2, reputation(4, 2, 2)),      # 8
        lead_row(3, reputation(1, 0, 1)),      # 2: no alcanza el mínimo
        lead_row(4, None),                     # sin histograma
        {**lead_row(5, reputation(9)), "maps_url": "https://www.google.com/maps/place/x/data=!3d-31!4d-64"},  # sin id de ficha
        lead_row(6, reputation(50, 10)),       # 60
    ]


def engine(store, apify=None, groq=None):
    apify, groq = apify or FakeApify(), groq or FakeGroq()
    return DeepAnalysis(store, apify_factory=lambda: apify, chat_factory=lambda: groq, tpm=250_000), apify, groq


def test_plan_picks_businesses_with_most_negatives_and_prices_only_what_is_missing(store):
    plan = plan_deep(rows(), "Veterinarias", DeepParams(max_businesses=2, reviews_per_business=25), store)
    assert [b["lead_id"] for b in plan["businesses"]] == ["lead-6", "lead-1"], "más reseñas negativas primero"
    assert [b["fetch"] for b in plan["businesses"]] == [25, 25], "con tope por negocio"
    reasons = {s["lead_id"]: s["reason"] for s in plan["skipped"]}
    assert "histograma" in reasons["lead-4"] and "ficha" in reasons["lead-5"] and "menos de 3" in reasons["lead-3"]
    assert reasons["lead-2"] == "fuera de la lista corta"
    assert plan["reviews_to_fetch"] == 50 and plan["apify_runs"] == 1
    assert plan["apify_cost_usd"] == pytest.approx(50 * 0.0006 + 0.00005, abs=1e-4)
    assert plan["suggested_max_cost_usd"] > plan["apify_cost_usd"]
    assert plan["needs_apify"] and plan["needs_groq"] and plan["minutes"] > 0


def test_full_run_builds_a_sector_report_with_literal_quotes(store):
    deep, apify, groq = engine(store)
    plan = deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=12))
    run_id = store.create_run({})
    report = deep.run(run_id, plan, max_cost_usd=plan["suggested_max_cost_usd"])

    sent = apify.inputs[0]
    assert sent["reviewsSort"] == "lowestRanking" and sent["personalData"] is False and sent["reviewsOrigin"] == "google"
    assert {i["maxReviews"] for i in apify.inputs} == {12, 8}, "cada corrida pide exactamente lo que falta"
    assert sum(apify.caps) == pytest.approx(plan["suggested_max_cost_usd"], abs=1e-3), "el tope se reparte entre corridas"

    assert report["coverage"]["businesses"] == 3
    assert report["coverage"]["reviews"] == store.stats()["analyzed"] > 0
    problems = {p["problem"]: p for p in report["problems"]}
    espera = problems["espera larga con turno"]
    assert espera["theme"] == "espera" and espera["businesses"] == 3 and espera["scope"] == "sector"
    assert set(espera["variants"]) == {"espera de dos horas", "demora de horas con turno"}, "las variantes se unificaron"
    assert all(q["text"].startswith("Esperé dos horas") for q in espera["quotes"])
    assert len({q["business"] for q in espera["quotes"]}) == 3, "citas de negocios distintos"
    assert problems["cobro mayor al acordado"]["severe"] > 0
    assert report["run"]["cost_usd"] > 0 and report["run"]["model"] == "fake-model"
    assert store.get_run(run_id)["cost_usd"] == report["run"]["cost_usd"]


def test_nothing_is_paid_or_classified_twice(store):
    deep, apify, groq = engine(store)
    params = DeepParams(reviews_per_business=12)
    first = deep.plan(rows(), "Veterinarias", params)
    deep.run(store.create_run({}), first, max_cost_usd=1)
    calls = (len(apify.inputs), groq.classify_calls, groq.merge_calls)

    again = deep.plan(rows(), "Veterinarias", params)
    assert again["reviews_to_fetch"] == 0 and again["reviews_to_classify"] == 0 and again["apify_cost_usd"] == 0
    report = deep.run(store.create_run({}), again, max_cost_usd=0)
    assert (len(apify.inputs), groq.classify_calls, groq.merge_calls) == calls, "todo sale de la base"
    assert report["problems"] and report["run"]["cost_usd"] == 0

    more = deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=20))
    assert [b["fetch"] for b in more["businesses"]] == [20, 20, 0], "si se pide más, solo se compra lo que falta"


def test_new_labels_are_merged_against_the_groups_already_known(store):
    deep, _, groq = engine(store)
    deep.run(store.create_run({}), deep.plan(rows()[:2], "Veterinarias", DeepParams(reviews_per_business=8)), max_cost_usd=1)
    before = groq.merge_calls
    deep.run(store.create_run({}), deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=8)), max_cost_usd=1)
    assert groq.merge_calls == before, "las etiquetas nuevas eran todas conocidas: no hace falta otra llamada"
    assert store.label_groups("veterinarias")[(2, "espera de dos horas")] == "espera larga con turno"


def test_stop_after_download_keeps_reviews_and_returns_partial_report(store):
    deep, apify, groq = engine(store)
    plan = deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=8))
    stop = {"now": False}
    deep.apify_factory = lambda: _stop_after(apify, stop)
    report = deep.run(store.create_run({}), plan, max_cost_usd=1, should_stop=lambda: stop["now"])
    assert store.stats()["reviews"] > 0 and groq.classify_calls == 0
    assert report["run"]["stopped"] and report["coverage"]["reviews"] == 0


def _stop_after(apify, stop):
    class StopsAfterFirstRun:
        def run_actor(self, *a, **kw):
            result = apify.run_actor(*a, **kw)
            stop["now"] = True
            return result
    return StopsAfterFirstRun()


def test_apify_failure_is_an_error_but_previous_data_survives(store):
    deep, _, _ = engine(store, apify=FakeApify(fail=True))
    plan = deep.plan(rows(), "Veterinarias", DeepParams())
    with pytest.raises(DeepError, match="Sin crédito"):
        deep.run(store.create_run({}), plan, max_cost_usd=1)
    assert store.stats()["businesses"] == len(plan["businesses"])


def test_no_personal_data_of_reviewers_is_stored(store, tmp_path):
    deep, _, _ = engine(store)
    deep.run(store.create_run({}), deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=5)), max_cost_usd=1)
    conn = sqlite3.connect(tmp_path / "deep.db")
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert "NO GUARDAR" not in dump and "reviewerNumberOfReviews" not in dump and "isLocalGuide" not in dump
    assert "ajena" not in dump, "las reseñas que no son de los negocios pedidos se descartan"
