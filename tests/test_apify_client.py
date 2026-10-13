import httpx
import pytest

from gmaps_scraper.providers.apify import REVIEWS_ACTOR, ApifyClient, ApifyError

TOKEN = "token_falso_de_prueba"


def make_client(handler, **kwargs) -> ApifyClient:
    return ApifyClient(TOKEN, client=httpx.Client(transport=httpx.MockTransport(handler)), settle_wait_s=0, **kwargs)


def test_full_run_polls_until_done_settles_cost_and_pages_the_dataset():
    calls = {"status": 0}
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in str(request.url), "el token va en la cabecera, no en la URL"
        path = request.url.path
        if request.method == "POST" and path.endswith(f"/acts/{REVIEWS_ACTOR}/runs"):
            seen["params"] = dict(request.url.params)
            seen["input"] = request.content
            return httpx.Response(201, json={"data": {"id": "run1", "status": "READY", "defaultDatasetId": "ds1"}})
        if path.endswith("/actor-runs/run1"):
            calls["status"] += 1
            if calls["status"] == 1:  # todavía corriendo
                return httpx.Response(200, json={"data": {"id": "run1", "status": "RUNNING"}})
            if calls["status"] == 2:  # terminó: el costo todavía es solo el cargo de inicio
                return httpx.Response(200, json={"data": {
                    "id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "ds1",
                    "usageTotalUsd": 0.00005, "stats": {"runTimeSecs": 12.5}}})
            return httpx.Response(200, json={"data": {"id": "run1", "status": "SUCCEEDED", "usageTotalUsd": 0.072}})
        if path.endswith("/datasets/ds1/items"):
            offset = int(request.url.params["offset"])
            return httpx.Response(200, json=[{"n": i} for i in range(offset, min(offset + 1000, 1500))])
        return httpx.Response(404, json={"error": {"message": "ruta inesperada"}})

    run = make_client(handler, poll_wait_s=0).run_actor(REVIEWS_ACTOR, {"maxReviews": 5}, max_cost_usd=0.3)
    assert run.status == "SUCCEEDED" and run.dataset_id == "ds1" and run.duration_s == 12.5
    assert run.cost_usd == 0.072, "debe devolver el costo ya asentado, no el del primer momento"
    assert len(run.items) == 1500, "pagina el dataset de a 1000"
    assert seen["params"] == {"maxTotalChargeUsd": "0.3"}
    assert b'"maxReviews"' in seen["input"]


def test_failed_run_raises_with_state():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(201, json={"data": {"id": "r2", "status": "READY"}})
        return httpx.Response(200, json={"data": {"id": "r2", "status": "FAILED", "statusMessage": "Se acabó el crédito"}})

    with pytest.raises(ApifyError, match="FAILED.*Se acabó el crédito"):
        make_client(handler, poll_wait_s=0).run_actor(REVIEWS_ACTOR, {})


@pytest.mark.parametrize("status, expected", [(401, "token inválido"), (402, "sin crédito"), (404, "no encontrado")])
def test_http_errors_are_translated_and_never_leak_the_token(status, expected):
    def handler(request):
        return httpx.Response(status, json={"error": {"message": f"fallo con {TOKEN} adentro"}})

    with pytest.raises(ApifyError) as exc:
        make_client(handler).whoami()
    assert expected in str(exc.value) and exc.value.status == status
    assert TOKEN not in str(exc.value)


def test_missing_token_is_rejected_and_input_schema_is_parsed():
    with pytest.raises(ApifyError, match="APIFY_TOKEN"):
        ApifyClient("")

    def handler(request):
        return httpx.Response(200, json={"data": {"inputSchema": '{"properties": {"reviewsSort": {"enum": ["newest"]}}}'}})

    assert make_client(handler).input_schema()["properties"]["reviewsSort"]["enum"] == ["newest"]
