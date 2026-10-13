import pytest

from gmaps_scraper.api import deep as deep_api
from gmaps_scraper.deep.pipeline import DeepAnalysis
from tests.deep_fakes import FakeApify, FakeGroq
from tests.test_api import make_client, start, wait_finished, wait_until  # noqa: F401  (make_client es un fixture)


def fake_engine(store):
    return DeepAnalysis(store, apify_factory=FakeApify, chat_factory=FakeGroq, tpm=250_000)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(deep_api, "is_configured", lambda name: True)


def searched(make_client, n=3):
    client = make_client(n=n, deep_engine_factory=fake_engine)
    run = start(client, categories=["peluquerias"])
    wait_finished(client, run["id"])
    return client, run["id"]


def test_deep_analysis_end_to_end(make_client, configured):
    client, search_id = searched(make_client)
    body = {"run_ids": [search_id], "reviews_per_business": 10}

    plan = client.post("/api/sector/deep/estimate", json=body).json()
    assert plan["sector"] == "peluquerias" and len(plan["businesses"]) == 3
    assert plan["reviews_to_fetch"] == 30 and plan["apify_cost_usd"] > 0 and plan["integrations"] == {"apify": True, "groq": True}

    too_low = client.post("/api/sector/deep", json={**body, "max_cost_usd": 0.001})
    assert too_low.status_code == 409 and "volvé a estimar" in too_low.json()["detail"]

    r = client.post("/api/sector/deep", json={**body, "max_cost_usd": plan["suggested_max_cost_usd"]})
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    run = wait_until(lambda: (x := client.get(f"/api/sector/deep/{run_id}").json())["status"] != "running" and x,
                     what="fin del análisis profundo")
    assert run["status"] == "done", run.get("error")
    assert run["progress"]["stage"] == "done" and run["cost_usd"] > 0
    assert run["params"]["lead_ids"] and run["params"]["max_cost_usd"] == plan["suggested_max_cost_usd"]
    report = run["report"]
    top = report["problems"][0]
    assert top["problem"] == "espera larga con turno" and top["businesses"] == 3 and top["scope"] == "sector"

    detail = client.get(f"/api/sector/deep/{run_id}/problem", params={"theme": "espera", "problem": top["problem"]}).json()
    assert len(detail["quotes"]) == top["reviews"] and all(q["text"] for q in detail["quotes"])
    assert client.get(f"/api/sector/deep/{run_id}/problem", params={"theme": "espera", "problem": "nada"}).status_code == 404

    assert client.post(f"/api/sector/deep/{run_id}/stop").status_code == 409, "ya terminó"
    assert [x["id"] for x in client.get("/api/sector/deep").json()] == [run_id]
    assert client.get("/api/sector/deep/999").status_code == 404

    again = client.post("/api/sector/deep/estimate", json=body).json()
    assert again["reviews_to_fetch"] == 0 and again["apify_cost_usd"] == 0, "lo ya comprado no se vuelve a pagar"


def test_deep_analysis_requires_keys(make_client, monkeypatch):
    monkeypatch.setattr(deep_api, "is_configured", lambda name: False)
    client, search_id = searched(make_client)
    r = client.post("/api/sector/deep", json={"run_ids": [search_id], "max_cost_usd": 1})
    assert r.status_code == 503 and "APIFY_TOKEN" in r.json()["detail"]


def test_deep_estimate_validates_input(make_client, configured):
    client, search_id = searched(make_client)
    assert client.post("/api/sector/deep/estimate", json={"run_ids": []}).status_code == 422
    assert client.post("/api/sector/deep/estimate", json={"run_ids": [999]}).status_code == 404
    other = client.post("/api/sector/deep/estimate", json={"run_ids": [search_id], "category": "dentistas"}).json()
    assert other["businesses"] == [] and other["sector"] == "dentistas"
    r = client.post("/api/sector/deep", json={"run_ids": [search_id], "category": "dentistas", "max_cost_usd": 1})
    assert r.status_code == 422
