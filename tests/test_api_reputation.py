"""API: reputación en los resultados, zona cuadrada, análisis del sector e integraciones."""
import pytest

from gmaps_scraper.api.schemas import SearchIn
from tests.test_api import make_client, start, wait_finished  # noqa: F401  (make_client es un fixture)


def test_results_carry_reputation_and_can_be_filtered_by_complaint_ratio(make_client):
    client = make_client(n=4, delay=0.05)
    run_id = start(client)["id"]
    wait_finished(client, run_id)

    results = {r["name"]: r for r in client.get(f"/api/searches/{run_id}/results").json()}
    rep = results["Negocio 1"]["reputation"]
    assert rep["total"] == 10 + 1 + 2 + 5 + 55 and rep["stars"]["1"] == 10
    assert rep["negative_ratio"] == pytest.approx(11 / 73, abs=1e-3)
    assert rep["positive_ratio"] == pytest.approx(60 / 73, abs=1e-3)
    assert rep["topics"][0] == {"topic": "teléfono", "count": 3}
    assert rep["reviews"][0] == {"stars": 1, "date": "Hace 2 meses", "text": "Nunca atienden el teléfono.",
                                 "owner_replied": False}

    # Negocio 4: (40 + 4) reseñas de 1-2 estrellas sobre 40 + 4 + 2 + 5 + 40 = 91
    complaining = client.get(f"/api/searches/{run_id}/results", params={"min_negative_ratio": 0.4}).json()
    assert [r["name"] for r in complaining] == ["Negocio 4"]
    assert len(client.get(f"/api/searches/{run_id}/results", params={"min_negative_ratio": 0}).json()) == 4

    export = client.get(f"/api/searches/{run_id}/export", params={"format": "csv"})
    assert "ratio_quejas" in export.text.splitlines()[0]


def test_square_zone_builds_a_centered_rectangle(make_client):
    client = make_client()
    body = {"zone": {"mode": "coord", "coord": "-31.4135, -64.1811", "shape": "square", "side_km": 2},
            "categories": ["x"]}
    run = client.post("/api/searches", json=body).json()
    assert run["zone"] == "Cuadrado de 2 km alrededor de -31.413500, -64.181100"
    params = run["params"]
    assert params["shape"] == "square" and params["side_km"] == 2 and params["radius_km"] == 0
    min_lat, max_lat, min_lon, max_lon = (float(v) for v in params["bbox"].split(","))
    assert (min_lat + max_lat) / 2 == pytest.approx(-31.4135, abs=1e-5) and min_lon < -64.1811 < max_lon
    wait_finished(client, run["id"])

    for bad in ({"mode": "coord", "coord": "-31.41, -64.18", "shape": "square"},
                {"mode": "coord", "coord": "-31.41, -64.18", "shape": "square", "side_km": 0}):
        assert client.post("/api/searches", json={"zone": bad}).status_code == 422


def test_with_reputation_flag_reaches_the_cli():
    zone = {"mode": "coord", "coord": "-31.41, -64.18", "radius_km": 1}
    assert "--no-reputation" not in SearchIn(zone=zone).to_cli_args()
    assert "--no-reputation" in SearchIn(zone=zone, with_reputation=False).to_cli_args()


def test_sector_basic_endpoint(make_client):
    client = make_client(n=4, delay=0.05)
    first = start(client)["id"]
    wait_finished(client, first)
    second = start(client)["id"]  # los mismos negocios en otra búsqueda: no se cuentan dos veces
    wait_finished(client, second)

    r = client.get("/api/sector", params={"run_ids": f"{first},{second}"})
    assert r.status_code == 200
    data = r.json()
    assert [run["id"] for run in data["runs"]] == [first, second]
    analysis = data["analysis"]
    assert analysis["businesses"] == 4 and analysis["web"]["none"]["count"] == 2  # Negocios 1 y 3 sin web
    assert analysis["reputation"]["analyzed"] == 4
    assert analysis["by_category"][0]["category"] == "peluquerias"
    assert analysis["topics"][0]["topic"] in ("teléfono", "recepcionista")
    only_cat = client.get("/api/sector", params={"run_ids": str(first), "category": "otra"}).json()
    assert only_cat["analysis"]["businesses"] == 0

    assert client.get("/api/sector", params={"run_ids": "x"}).status_code == 422
    assert client.get("/api/sector", params={"run_ids": " , "}).status_code == 422
    assert client.get("/api/sector", params={"run_ids": "999"}).status_code == 404


def test_integrations_report_configuration_without_leaking_secrets(make_client, monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "token_super_secreto")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_MODEL", "modelo-x")
    client = make_client()
    r = client.get("/api/integrations")
    assert r.status_code == 200 and "token_super_secreto" not in r.text
    body = r.json()
    assert body["apify"] == {"configured": True}
    assert body["groq"]["model"] == "modelo-x"
