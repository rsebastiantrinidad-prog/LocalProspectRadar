from gmaps_scraper.config import DEFAULT_CATEGORIES
from tests.test_api import make_client, start, wait_finished  # noqa: F401  (make_client es un fixture)


def preview(client, step_km=0.5, **zone):
    body = {"zone": {"mode": "coord", **zone}, "step_km": step_km, "categories": ["veterinarias"]}
    return client.post("/api/zone/preview", json=body)


def test_circle_preview_has_the_same_grid_the_scraper_uses(make_client):
    client = make_client()
    r = preview(client, coord="-31.4201, -64.1888", radius_km=1)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["shape"] == "circle" and data["center"] == [-31.4201, -64.1888] and data["radius_km"] == 1
    assert data["points_total"] == len(data["points"]) > 1 and data["searches"] == data["points_total"]
    assert data["points"][0] == [-31.4201, -64.1888], "del centro hacia afuera"
    assert "1 km alrededor de -31.420100, -64.188800" in data["label"]


def test_square_preview_and_single_point(make_client):
    client = make_client()
    square = preview(client, coord="-31.42, -64.18", shape="square", side_km=2).json()
    min_lat, max_lat, min_lon, max_lon = square["bbox"]
    assert square["shape"] == "square" and min_lat < -31.42 < max_lat and min_lon < -64.18 < max_lon
    assert square["radius_km"] is None and "Cuadrado de 2 km" in square["label"]
    single = preview(client, coord="-31.42, -64.18", radius_km=0).json()
    assert single["points"] == [[-31.42, -64.18]] and single["searches"] == 1


def test_preview_counts_every_default_category_when_none_is_chosen(make_client):
    client = make_client()
    r = client.post("/api/zone/preview", json={"zone": {"mode": "coord", "coord": "-31.42, -64.18"}, "categories": []})
    assert r.json()["categories"] == len(DEFAULT_CATEGORIES) and r.json()["searches"] == len(DEFAULT_CATEGORIES)


def test_preview_rejects_what_it_cannot_draw(make_client):
    client = make_client()
    bad = preview(client, coord="hola")
    assert bad.status_code == 422 and "No se reconoce la coordenada" in bad.text
    text = client.post("/api/zone/preview", json={"zone": {"mode": "text", "location": "Palermo"}})
    assert text.status_code == 422


def test_search_list_counts_businesses_without_own_site(make_client):
    client = make_client(n=3)  # el scraper falso alterna: 1 y 3 sin web, 2 con dominio propio
    run = start(client, categories=["peluquerias"])
    wait_finished(client, run["id"])
    listed = client.get("/api/searches").json()[0]
    assert listed["results_count"] == 3 and listed["no_web_count"] == 2
    assert client.get(f"/api/searches/{run['id']}").json()["no_web_count"] == 2
