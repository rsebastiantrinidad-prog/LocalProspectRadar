import threading

import pytest

from gmaps_scraper.api import deep as deep_api
from gmaps_scraper.deep.pipeline import DeepAnalysis
from gmaps_scraper.deep.store import DeepStore
from tests.deep_fakes import FakeApify, FakeGroq
from tests.test_api import make_client, start, wait_until  # noqa: F401  (make_client es un fixture)


def fake_engine(store, **kwargs):
    return DeepAnalysis(store, apify_factory=FakeApify, chat_factory=FakeGroq, tpm=250_000, **kwargs)


class GatedEngine(DeepAnalysis):
    """Retoma recién cuando el test abre `gate`: así se ve el análisis "en curso" sin depender de tiempos."""

    def __init__(self, store, gate: threading.Event, **kwargs) -> None:
        super().__init__(store, apify_factory=FakeApify, chat_factory=FakeGroq, tpm=250_000, **kwargs)
        self.gate = gate

    def resume_sector(self, *args, **kwargs) -> dict:
        assert self.gate.wait(10), "el test no abrió la reanudación"
        return super().resume_sector(*args, **kwargs)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(deep_api, "is_configured", lambda name: True)


BODY = {"category": " Peluquerías ", "coord": "-31.4201, -64.1888", "radius_km": 2, "discover_limit": 5,
        "max_businesses": 3, "reviews_per_business": 10}


def finished(client, run_id):
    return wait_until(lambda: (x := client.get(f"/api/sector/deep/{run_id}").json())["status"] != "running" and x,
                      what="fin del análisis del sector")


def test_sector_analysis_is_independent_from_searches(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)

    est = client.post("/api/sector/deep/estimate", json=BODY).json()
    assert est["max_reviews"] == 30 and est["max_cost_usd"] > 0 and est["integrations"] == {"apify": True, "groq": True}
    assert est["minutes"]["discover"] > 0 and est["busy"] == {"search": False, "deep": None}

    r = client.post("/api/sector/deep", json={**BODY, "max_cost_usd": est["suggested_max_cost_usd"]})
    assert r.status_code == 202, r.text
    run = finished(client, r.json()["id"])
    assert run["status"] == "done", run.get("error")
    assert run["params"]["sector"] == "peluquerías" and len(run["params"]["lead_ids"]) == 3
    assert run["progress"]["discover"]["found"] == 3 and run["progress"]["stage"] == "done"
    report = run["report"]
    assert report["discovery"]["found"] == 3 and report["discovery"]["analyzed"] == 3
    top = next(p for p in report["problems"] if p["problem"] == "espera larga con turno")
    assert top["businesses"] == 3 and top["scope"] == "sector"

    detail = client.get(f"/api/sector/deep/{run['id']}/problem", params={"theme": "espera", "problem": top["problem"]}).json()
    assert len(detail["quotes"]) == top["reviews"]
    assert client.post(f"/api/sector/deep/{run['id']}/stop").status_code == 409, "ya terminó"

    # nada quedó en el historial de búsquedas ni en Mis prospectos
    assert client.get("/api/searches").json() == [] and client.get("/api/prospects").json() == []


def test_sector_input_is_validated(make_client, configured):
    client = make_client(deep_engine_factory=fake_engine)
    bad = client.post("/api/sector/deep/estimate", json={**BODY, "coord": "hola"})
    assert bad.status_code == 422 and "No se reconoce la coordenada" in bad.text
    assert client.post("/api/sector/deep/estimate", json={**BODY, "category": ""}).status_code == 422
    assert client.post("/api/sector/deep", json=BODY).status_code == 422, "falta el gasto máximo"
    assert client.get("/api/sector/deep/999").status_code == 404


def test_sector_analysis_requires_keys(make_client, monkeypatch):
    monkeypatch.setattr(deep_api, "is_configured", lambda name: name == "GROQ_API_KEY")
    client = make_client(deep_engine_factory=fake_engine)
    r = client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1})
    assert r.status_code == 503 and "APIFY_TOKEN" in r.json()["detail"]


def test_maps_scraper_runs_one_at_a_time(make_client, configured):
    client = make_client(n=40, delay=0.1, deep_engine_factory=fake_engine)  # buscador lento: ~4 s
    search = start(client, categories=["peluquerias"])
    busy = client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1})
    assert busy.status_code == 409 and "búsqueda de negocios en curso" in busy.json()["detail"]
    assert client.post("/api/sector/deep/estimate", json=BODY).json()["busy"]["search"] is True
    client.post(f"/api/searches/{search['id']}/stop")
    wait_until(lambda: client.get(f"/api/searches/{search['id']}").json()["status"] != "running", what="fin de la búsqueda")

    deep = client.post("/api/sector/deep", json={**BODY, "discover_limit": 40, "max_cost_usd": 1}).json()
    blocked = client.post("/api/searches", json={"zone": {"mode": "text", "location": "Córdoba"}})
    assert blocked.status_code == 409 and "análisis del sector" in blocked.json()["detail"]
    assert client.post(f"/api/sector/deep/{deep['id']}/stop").status_code == 202
    stopped = finished(client, deep["id"])
    assert stopped["status"] == "stopped" and stopped["report"]["run"]["stopped"] is True


def test_dashboard_joins_everything_captured_for_crossing(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)
    assert client.get("/api/sector/dashboard").json()["businesses"] == [], "sin análisis, el panel está vacío"
    r = client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1})
    finished(client, r.json()["id"])

    data = client.get("/api/sector/dashboard").json()
    assert data["sectors"] == ["peluquerías"] and {t["key"] for t in data["themes"]} >= {"espera", "trato", "precios"}
    biz = {b["id"]: b for b in data["businesses"]}
    assert len(biz) == 3 and all(b["analyzed"] > 0 for b in biz.values())
    # lo que vio el buscador de Maps (base del sector) viene con cada negocio
    assert {b["website_type"] for b in biz.values()} == {"none", "custom_domain"}
    assert all(b["phone"] and b["negative_ratio"] is not None for b in biz.values())
    row = next(r for r in data["reviews"] if r[5])
    review_id, lead_id, stars, month, replied, problems = row
    assert lead_id in biz and 1 <= stars <= 3 and len(month) == 7 and replied is False
    assert ["espera", "espera larga con turno", 2] in [p for r in data["reviews"] for p in r[5]], "con la etiqueta unificada"

    ids = list(biz)
    quotes = client.post("/api/sector/evidence", json={"lead_ids": ids, "theme": "espera", "problem": "espera larga con turno"}).json()["quotes"]
    assert quotes and all(q["theme"] == "espera" and q["text"].startswith("Esperé") for q in quotes)
    assert quotes == sorted(quotes, key=lambda q: q["date"], reverse=True), "más nuevas primero"
    assert client.post("/api/sector/evidence", json={"lead_ids": ids, "since": "2099-01"}).json()["quotes"] == []
    assert client.post("/api/sector/evidence", json={"lead_ids": ids, "since": "enero"}).status_code == 422


def test_dashboard_businesses_go_to_my_prospects(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)
    finished(client, client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1}).json()["id"])
    biz = client.get("/api/sector/dashboard").json()["businesses"]
    assert all(not b["saved"] and len(b["fetched_at"]) == 10 for b in biz), "con la fecha hasta la que llegan sus reseñas"

    ids = [b["id"] for b in biz]
    r = client.post("/api/sector/prospects", json={"lead_ids": ids[:2] + ["no-existe"]})
    assert r.status_code == 200
    assert {k: r.json()[k] for k in ("saved", "new", "missing")} == {"saved": 2, "new": 2, "missing": ["no-existe"]}
    prospects = {p["id"]: p for p in client.get("/api/prospects").json()}
    assert set(prospects) == set(ids[:2])
    # con lo que vio el buscador de Maps: web, teléfono y rating
    original = {b["id"]: b for b in biz}
    for lead_id, p in prospects.items():
        assert p["status"] == "pendiente" and p["phone"] == original[lead_id]["phone"]
        assert p["website_type"] == original[lead_id]["website_type"] and p["query_category"]
    events = client.get(f"/api/prospects/{ids[0]}/events").json()
    assert events[0]["detail"] == "Guardado desde el análisis del sector (peluquerías)"

    # el panel ya los marca, y guardarlos otra vez no duplica ni reinicia su seguimiento
    client.patch(f"/api/prospects/{ids[0]}", json={"status": "contactado"})
    assert {b["id"] for b in client.get("/api/sector/dashboard").json()["businesses"] if b["saved"]} == set(ids[:2])
    again = client.post("/api/sector/prospects", json={"lead_ids": ids})
    assert {k: again.json()[k] for k in ("saved", "new", "missing")} == {"saved": 3, "new": 1, "missing": []}
    assert next(p for p in client.get("/api/prospects").json() if p["id"] == ids[0])["status"] == "contactado"
    assert client.post("/api/sector/prospects", json={"lead_ids": []}).status_code == 422


def test_integrations_tell_when_groq_ran_out_of_daily_quota(make_client):
    from gmaps_scraper.deep.classifier import QUOTA

    client = make_client()
    QUOTA.clear()
    assert client.get("/api/integrations").json()["groq"]["quota"] is None, "con cupo: nada que avisar"
    QUOTA.hit(900, 200000)
    try:
        quota = client.get("/api/integrations").json()["groq"]["quota"]
        assert quota["daily_limit"] == 200000 and quota["until"] > quota["since"]
    finally:
        QUOTA.clear()


def test_estimate_says_whether_the_analysis_fits_in_todays_groq_quota(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)
    est = client.post("/api/sector/deep/estimate", json=BODY).json()
    g = est["groq"]
    assert g["daily_limit"] == 200_000 and g["available"] == 200_000 and g["fits"] is True
    assert g["reviews"] == 27 and g["tokens_needed"] == 27 * g["tokens_per_review"], "3 negocios x 10 reseñas, 90% con texto"
    big = client.post("/api/sector/deep/estimate", json={**BODY, "max_businesses": 100, "reviews_per_business": 200}).json()["groq"]
    assert not big["fits"] and big["suggest"]["max_businesses"] < 100 and big["wait_s"] is None

    # lo que gasta un análisis queda en la cuenta del cupo
    run = finished(client, client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1}).json()["id"])
    assert run["status"] == "done"
    budget = client.get("/api/integrations").json()["groq"]["budget"]
    assert budget["daily_limit"] == 200_000 and budget["available"] < 200_000


def test_a_stopped_analysis_can_be_resumed_from_where_it_was(make_client, configured, tmp_path):
    gate = threading.Event()
    client = make_client(n=3, deep_engine_factory=lambda store, **kw: GatedEngine(store, gate, **kw))
    run = finished(client, client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1}).json()["id"])
    assert client.post(f"/api/sector/deep/{run['id']}/resume").status_code == 409, "ya terminó"

    store = DeepStore(tmp_path / "deep.db")  # lo deja como si se hubiera detenido
    store.update_run(run["id"], status="stopped")
    cost = store.get_run(run["id"])["cost_usd"]
    r = client.post(f"/api/sector/deep/{run['id']}/resume")
    assert r.status_code == 202 and r.json()["status"] == "running"
    gate.set()
    done = finished(client, run["id"])
    assert done["status"] == "done" and done["report"]["coverage"]["businesses"] == 3
    assert done["cost_usd"] == pytest.approx(cost), "no se pagó de nuevo"

    # sin negocios elegidos no hay desde dónde retomar; y un análisis inexistente es 404
    early = store.create_run({"sector": "x", "lead_ids": []})
    store.finish_run(early, "stopped")
    assert client.post(f"/api/sector/deep/{early}/resume").status_code == 409
    assert client.post("/api/sector/deep/999/resume").status_code == 404


def test_resume_needs_the_keys(make_client, monkeypatch, tmp_path):
    monkeypatch.setattr(deep_api, "is_configured", lambda name: name == "GROQ_API_KEY")
    client = make_client(deep_engine_factory=fake_engine)
    run_id = DeepStore(tmp_path / "deep.db").create_run({"lead_ids": ["a"]})
    r = client.post(f"/api/sector/deep/{run_id}/resume")
    assert r.status_code == 503 and "APIFY_TOKEN" in r.json()["detail"]


def test_skip_ahead_only_applies_to_a_running_classification(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)
    assert client.post("/api/sector/deep/999/skip").status_code == 404
    run = finished(client, client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1}).json()["id"])
    r = client.post(f"/api/sector/deep/{run['id']}/skip")
    assert r.status_code == 409 and "no está en curso" in r.json()["detail"]


def test_ctrl_c_still_tells_the_running_analysis_to_stop(tmp_path):
    """Con Ctrl+C el cierre llega cancelado: igual hay que avisarle al análisis que se detenga, o el proceso queda
    colgado esperando el cupo de Groq."""
    import asyncio

    from gmaps_scraper.api.app import create_app

    app = create_app(db_path=tmp_path / "leads.db", runs_dir=tmp_path / "runs", log_dir=tmp_path / "logs",
                     frontend_dir=tmp_path / "sin_front", configure_logging=False, deep_engine_factory=fake_engine)
    runner = app.state.deep_runner

    async def main():
        ready = asyncio.Event()

        async def serve():
            async with app.router.lifespan_context(app):
                ready.set()
                await asyncio.sleep(3600)

        task = asyncio.create_task(serve())
        await ready.wait()
        task.cancel()  # lo que hace Ctrl+C con uvicorn
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert runner._stop.is_set()



def test_dashboard_businesses_can_go_to_a_chosen_list(make_client, configured):
    client = make_client(n=3, deep_engine_factory=fake_engine)
    finished(client, client.post("/api/sector/deep", json={**BODY, "max_cost_usd": 1}).json()["id"])
    ids = [b["id"] for b in client.get("/api/sector/dashboard").json()["businesses"]]
    norte = client.post("/api/prospect-lists", json={"name": "Norte"}).json()["id"]
    assert client.post("/api/sector/prospects", json={"lead_ids": ids[:1], "list_id": 999}).status_code == 422
    r = client.post("/api/sector/prospects", json={"lead_ids": ids[:2], "list_id": norte}).json()
    assert r["list_id"] == norte and r["new"] == 2
    assert {p["id"] for p in client.get("/api/prospects", params={"list_id": norte}).json()} == set(ids[:2])
    # ya están en Norte: guardarlos en la primera lista no los muda, salvo que se pida
    general = client.get("/api/prospect-lists").json()[0]["id"]
    r = client.post("/api/sector/prospects", json={"lead_ids": ids[:1], "list_id": general}).json()
    assert [e["list_name"] for e in r["elsewhere"]] == ["Norte"] and r["moved"] == 0
    r = client.post("/api/sector/prospects", json={"lead_ids": ids[:1], "list_id": general, "move_existing": True}).json()
    assert r["moved"] == 1
