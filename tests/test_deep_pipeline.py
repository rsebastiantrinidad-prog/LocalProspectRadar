import json
import sqlite3

import pytest

from gmaps_scraper.deep.classifier import QUOTA
from gmaps_scraper.deep.pipeline import DeepAnalysis, DeepError, DeepParams, plan_deep
from gmaps_scraper.llm.client import LLMError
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


# --------------------------------------------------------------------------- análisis independiente del sector

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from gmaps_scraper.deep.pipeline import SectorRequest, estimate_sector  # noqa: E402

FAKE_SCRAPER = Path(__file__).parent / "fake_scraper.py"


def fake_builder(n=4):
    def build(args, run_id, stop_file, db_path):
        return [sys.executable, str(FAKE_SCRAPER), "--db", str(db_path), "--run-id", str(run_id),
                "--stop-file", str(stop_file), "--n", str(n), "--delay", "0"]
    return build


def sector_engine(store, tmp_path, n=4):
    apify, groq = FakeApify(), FakeGroq()
    deep = DeepAnalysis(store, apify_factory=lambda: apify, chat_factory=lambda: groq, tpm=250_000,
                        sector_db=tmp_path / "sector.db", runs_dir=tmp_path / "runs", command_builder=fake_builder(n))
    return deep, apify


def test_estimate_gives_upper_bounds_before_discovering(store):
    request = SectorRequest("veterinarias", -31.42, -64.18, radius_km=3, discover_limit=60,
                            params=DeepParams(max_businesses=25, reviews_per_business=30))
    est = estimate_sector(request)
    assert est["max_reviews"] == 750 and est["max_cost_usd"] == pytest.approx(750 * 0.0006 + 4 * 0.00005, abs=1e-4)
    assert est["suggested_max_cost_usd"] >= est["max_cost_usd"] and est["search_points"] > 1
    assert est["minutes"]["total"] == pytest.approx(est["minutes"]["discover"] + est["minutes"]["analysis"], abs=0.11)


def test_sector_analysis_discovers_its_own_businesses_and_reports(store, tmp_path):
    deep, apify = sector_engine(store, tmp_path)
    run_id = store.create_run({"sector": "peluquerias"})
    request = SectorRequest("peluquerias", -31.42, -64.18, radius_km=2, discover_limit=4,
                            params=DeepParams(max_businesses=3, reviews_per_business=8))
    report = deep.run_sector(run_id, request, max_cost_usd=1)
    assert report["discovery"]["found"] == 4 and report["discovery"]["analyzed"] == 3
    assert report["discovery"]["skipped"] == {"fuera de la lista corta": 1}
    assert report["problems"] and report["coverage"]["businesses"] == 3
    assert len(store.get_run(run_id)["params"]["lead_ids"]) == 3, "la corrida guarda qué negocios analizó"
    assert store.get_run(run_id)["progress"]["discover"]["found"] == 4
    assert not deep.discovering
    # los negocios relevados quedan en su propia base, no en la de búsquedas
    assert (tmp_path / "sector.db").exists() and not (tmp_path / "leads.db").exists()


def test_budget_leaves_out_the_least_complained_businesses(store, tmp_path):
    deep, apify = sector_engine(store, tmp_path)
    request = SectorRequest("peluquerias", -31.42, -64.18, discover_limit=4,
                            params=DeepParams(max_businesses=4, reviews_per_business=10))
    run_id = store.create_run({})
    report = deep.run_sector(run_id, request, max_cost_usd=0.013)  # alcanza para 2 negocios de 10 reseñas
    assert report["discovery"]["analyzed"] == 2 and report["discovery"]["left_out_for_budget"] == 2
    assert sum(len(i["startUrls"]) * i["maxReviews"] for i in apify.inputs) == 20
    # lo ya comprado no se vuelve a pagar: esos 2 negocios entran aunque el gasto máximo sea mínimo
    again = deep.run_sector(store.create_run({}), request, max_cost_usd=0.001)
    assert again["discovery"]["analyzed"] == 2 and again["run"]["cost_usd"] == 0

    fresh = DeepStore(tmp_path / "otra.db")
    other, _ = sector_engine(fresh, tmp_path)
    with pytest.raises(DeepError, match="no alcanza"):
        other.run_sector(fresh.create_run({}), request, max_cost_usd=0.001)


class QuotaGroq(FakeGroq):
    """Groq sin cupo diario las primeras veces que se le pide clasificar."""

    def __init__(self, cuts: int) -> None:
        super().__init__()
        self.cuts = cuts

    def chat(self, messages, **kwargs):
        if "Reseñas:" in messages[-1]["content"] and self.cuts:
            self.cuts -= 1
            raise LLMError("429: Rate limit reached for model `m` on tokens per day (TPD): Limit 200000, Used 199999, "
                           "Requested 3000. Please try again in 0.2s.", status=429)
        return super().chat(messages, **kwargs)


def test_running_out_of_daily_quota_pauses_the_run_visibly_and_loses_nothing(store, monkeypatch):
    QUOTA.clear()
    deep, _, groq = engine(store, groq=QuotaGroq(cuts=2))
    deep.workers = 1
    snapshots = []
    update = store.update_run

    def spy(run_id, **parts):
        if "progress" in parts:
            snapshots.append(json.loads(json.dumps(parts["progress"])))
        return update(run_id, **parts)

    monkeypatch.setattr(store, "update_run", spy)
    plan = deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=12))
    run_id = store.create_run({})
    report = deep.run(run_id, plan, max_cost_usd=plan["suggested_max_cost_usd"])
    QUOTA.clear()

    paused = [s["classify"]["paused"] for s in snapshots if (s.get("classify") or {}).get("paused")]
    assert paused and paused[0]["reason"] == "daily" and paused[0]["until"] >= paused[0]["at"], "la pausa queda en el progreso"
    assert len({p["since"] for p in paused}) == 1, "la racha conserva cuándo empezó"
    final = snapshots[-1]["classify"]
    assert "paused" not in final, "al volver el cupo, deja de figurar en pausa"
    quota = final["quota"]
    assert quota["daily_limit"] == 200000 and quota["reviews_per_hour"] > 0 and quota["tokens_per_review"] > 0
    assert report["run"]["failed"] == 0 and report["coverage"]["reviews"] == store.stats()["analyzed"] > 0


def test_resuming_a_stopped_run_continues_where_it_left_off_and_never_repeats_work(store):
    deep, apify, groq = engine(store)
    plan = deep.plan(rows(), "Veterinarias", DeepParams(reviews_per_business=8))
    run_id = store.create_run({"sector": "veterinarias", "reviews_per_business": 8, "max_stars": 3, "max_cost_usd": 1,
                               "lead_ids": [b["lead_id"] for b in plan["businesses"]]})
    stop = {"now": False}
    deep.apify_factory = lambda: _stop_after(apify, stop)
    first = deep.run(run_id, plan, max_cost_usd=1, should_stop=lambda: stop["now"])
    store.finish_run(run_id, "stopped", report=first)
    spent = store.get_run(run_id)["cost_usd"]
    assert first["run"]["stopped"] and spent > 0 and groq.classify_calls == 0

    deep.apify_factory = lambda: apify
    report = deep.resume_sector(run_id)
    assert not report["run"]["stopped"] and report["coverage"]["businesses"] == 3
    assert report["coverage"]["reviews"] == store.stats()["analyzed"] > 0, "clasificó lo que había quedado pendiente"
    assert report["run"]["cost_usd"] >= spent and store.get_run(run_id)["cost_usd"] >= spent, "suma lo gastado antes"
    assert report["discovery"]["analyzed"] == 3

    paid, classified = len(apify.inputs), groq.classify_calls
    again = deep.resume_sector(run_id)  # ya estaba todo: no se paga ni se clasifica de nuevo
    assert len(apify.inputs) == paid and groq.classify_calls == classified
    assert again["coverage"]["reviews"] == report["coverage"]["reviews"]


def test_a_run_that_never_chose_its_businesses_cannot_be_resumed(store):
    deep, _, _ = engine(store)
    run_id = store.create_run({"sector": "veterinarias", "lead_ids": []})
    with pytest.raises(DeepError, match="antes de elegir los negocios"):
        deep.resume_sector(run_id)
