"""Pruebas de la API con un scraper falso: flujo completo sin abrir Google Maps."""
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gmaps_scraper.api.app import create_app
from gmaps_scraper.storage.database import LeadDatabase

FAKE = Path(__file__).parent / "fake_scraper.py"
TEXT_ZONE = {"mode": "text", "location": "Alta Córdoba, Córdoba"}


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def _make(n=3, delay=0.05, extra=(), **kwargs) -> TestClient:
        def builder(args, run_id, stop_file, db_path):
            return [sys.executable, str(FAKE), "--db", str(db_path), "--run-id", str(run_id),
                    "--stop-file", str(stop_file), "--n", str(n), "--delay", str(delay), *extra]

        app = create_app(
            db_path=tmp_path / "leads.db", runs_dir=tmp_path / "runs", log_dir=tmp_path / "logs",
            frontend_dir=tmp_path / "sin_front", command_builder=builder, configure_logging=False,
            poll_s=0.05, **kwargs,
        )
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


def start(client: TestClient, **body) -> dict:
    r = client.post("/api/searches", json={"zone": TEXT_ZONE, **body})
    assert r.status_code == 201, r.text
    return r.json()


def wait_until(predicate, timeout=20.0, what="condición"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"Se agotó el tiempo esperando: {what}")


def wait_finished(client: TestClient, run_id: int) -> dict:
    return wait_until(
        lambda: (r := client.get(f"/api/searches/{run_id}").json())["status"] != "running" and r,
        what=f"fin de la búsqueda #{run_id}",
    )


def read_sse(client: TestClient, run_id: int) -> list[tuple[str, dict]]:
    events, current = [], None
    with client.stream("GET", f"/api/searches/{run_id}/events") as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        for raw in resp.iter_lines():
            if raw.startswith("event: "):
                current = raw[7:]
            elif raw.startswith("data: ") and current:
                events.append((current, json.loads(raw[6:])))
                if current == "done":
                    break
    return events


# --------------------------------------------------------------------------- general

def test_health_config_and_home(make_client):
    client = make_client()
    assert client.get("/api/health").json() == {"status": "ok", "busy": False}
    cfg = client.get("/api/config").json()
    assert len(cfg["default_categories"]) == 35
    assert cfg["defaults"]["zoom"] == 15 and cfg["website_labels"]["none"] == "Sin web"
    assert "Local Prospect Radar" in client.get("/").text
    assert client.get("/api/active").json() == {"active": None}


@pytest.mark.parametrize("zone", [
    {"mode": "text", "location": "  "},
    {"mode": "coord", "coord": "hola"},
    {"mode": "coord", "coord": "-95, 10"},
    {"mode": "bbox", "bbox": [-31.40, -31.44, -64.21, -64.16]},
    {"mode": "bbox"},
    {"mode": "text", "location": "x", "radius_km": 99},
])
def test_invalid_zone_is_rejected(make_client, zone):
    client = make_client()
    assert client.post("/api/searches", json={"zone": zone}).status_code == 422
    assert client.get("/api/searches").json() == []  # no quedó una búsqueda a medias


def test_to_cli_args_for_each_zone_mode():
    from gmaps_scraper.api.schemas import SearchIn

    text = SearchIn(zone={"mode": "text", "location": " Palermo, Buenos Aires ", "radius_km": 2},
                    categories=["peluquerias, barberias"], limit=20)
    args = text.to_cli_args()
    assert args[:4] == ["--category", "peluquerias", "--category", "barberias"]
    assert ["--location", "Palermo, Buenos Aires"] == args[args.index("--location"):args.index("--location") + 2]
    assert text.zone_label() == "Palermo, Buenos Aires (+2 km)"

    coord = SearchIn(zone={"mode": "coord", "coord": "-31.3834964, -64.2052319", "radius_km": 0.5})
    args = coord.to_cli_args()
    assert args[args.index("--lat") + 1] == "-31.3834964" and args[args.index("--lon") + 1] == "-64.2052319"
    assert len(coord.resolved_categories()) == 35  # sin rubros: la lista por defecto
    assert coord.zone_label() == "0.5 km alrededor de -31.383496, -64.205232"
    assert coord.params()["lat"] == -31.3834964

    box = SearchIn(zone={"mode": "bbox", "bbox": [-31.44, -31.40, -64.21, -64.16]}, show_browser=True)
    args = box.to_cli_args()
    assert args[args.index("--bbox") + 1] == "-31.44,-31.4,-64.21,-64.16" and "--show-browser" in args


# --------------------------------------------------------------------------- flujo completo

def test_full_flow_search_results_save_export_delete(make_client):
    client = make_client(n=4, delay=0.2)
    run = start(client, categories=["peluquerias"], limit=4)
    run_id = run["id"]
    assert run["status"] == "running" and run["categories"] == ["peluquerias"]
    assert run["zone"] == "Alta Córdoba, Córdoba"

    # Mientras corre: hay una activa, no se puede lanzar otra ni borrar esta
    active = client.get("/api/active").json()
    assert active["active"]["run_id"] == run_id and active["search"]["id"] == run_id
    assert client.get("/api/health").json()["busy"] is True
    assert client.post("/api/searches", json={"zone": TEXT_ZONE}).status_code == 409
    assert client.delete(f"/api/searches/{run_id}").status_code == 409

    done = wait_finished(client, run_id)
    assert done["status"] == "done" and done["results_count"] == 4 and done["finished_at"]
    assert client.get("/api/active").json() == {"active": None}

    # Resultados: orden por score, flags y filtros
    results = client.get(f"/api/searches/{run_id}/results").json()
    assert [r["name"] for r in results] == ["Negocio 1", "Negocio 2", "Negocio 3", "Negocio 4"]
    assert results[0]["distance_km"] == 0.1 and results[0]["saved"] is False
    assert len(client.get(f"/api/searches/{run_id}/results", params={"only_no_web": True}).json()) == 2
    assert len(client.get(f"/api/searches/{run_id}/results", params={"min_score": 98}).json()) == 2
    assert client.get(f"/api/searches/{run_id}/results", params={"category": "barberias"}).json() == []

    # Guardar algunos en Mis prospectos
    assert client.get("/api/prospects").json() == []
    ids = [results[0]["id"], results[2]["id"]]
    assert client.post(f"/api/searches/{run_id}/save", json={"ids": ids}).json() == {"saved": 2}
    assert {p["id"] for p in client.get("/api/prospects").json()} == set(ids)
    saved_flags = {r["id"]: r["saved"] for r in client.get(f"/api/searches/{run_id}/results").json()}
    assert sum(saved_flags.values()) == 2
    assert len(client.get(f"/api/searches/{run_id}/results", params={"saved": True}).json()) == 2
    assert client.get("/api/stats").json()["total"] == 2

    # Exportaciones
    csv = client.get(f"/api/searches/{run_id}/export", params={"format": "csv", "ids": ids[0]})
    assert csv.status_code == 200 and "attachment" in csv.headers["content-disposition"]
    assert csv.headers["content-disposition"].endswith('.csv"')
    assert csv.text.count("\n") == 2 and "Negocio 1" in csv.text  # encabezado + 1 fila
    xlsx = client.get("/api/prospects/export")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK" and "spreadsheetml" in xlsx.headers["content-type"]

    # Quitar un prospecto y borrar la búsqueda no toca lo demás
    assert client.post("/api/prospects/remove", json={"ids": [ids[0]]}).json() == {"removed": 1}
    assert client.delete(f"/api/searches/{run_id}").status_code == 204
    assert client.get(f"/api/searches/{run_id}").status_code == 404
    assert client.get(f"/api/searches/{run_id}/results").status_code == 404
    assert [p["id"] for p in client.get("/api/prospects").json()] == [ids[1]]


def test_unknown_run_returns_404(make_client):
    client = make_client()
    for url in ("/api/searches/99", "/api/searches/99/results", "/api/searches/99/events"):
        assert client.get(url).status_code == 404
    assert client.post("/api/searches/99/save", json={"ids": ["x"]}).status_code == 404
    assert client.post("/api/searches/99/stop").status_code == 409
    assert client.delete("/api/searches/99").status_code == 404
    assert client.patch("/api/searches/99", json={"label": "x"}).status_code == 404


def test_renaming_a_search_shows_up_in_the_list_and_an_empty_label_reverts_to_the_zone(make_client):
    client = make_client()
    run_id = start(client)["id"]
    wait_finished(client, run_id)
    assert client.get(f"/api/searches/{run_id}").json()["label"] is None

    renamed = client.patch(f"/api/searches/{run_id}", json={"label": "  Ferreterías · criterio nuevo  "})
    assert renamed.json()["label"] == "Ferreterías · criterio nuevo"
    assert client.get("/api/searches").json()[0]["label"] == "Ferreterías · criterio nuevo"

    cleared = client.patch(f"/api/searches/{run_id}", json={"label": "   "})
    assert cleared.json()["label"] is None


# --------------------------------------------------------------------------- progreso en vivo

def test_sse_streams_progress_and_results(make_client):
    client = make_client(n=3, delay=0.25)
    run_id = start(client)["id"]
    events = read_sse(client, run_id)
    names = [e for e, _ in events]

    assert names[0] == "snapshot" and names[-1] == "done"
    snapshot, done = events[0][1], events[-1][1]
    assert snapshot["finished"] is False and snapshot["limit"] == 50
    assert done["status"] == "done" and done["results"] == 3 and done["returncode"] == 0

    # Sin huecos ni duplicados: lo que ya estaba al conectar + lo que llegó como evento = todo
    result_events = [d for e, d in events if e == "result"]
    assert snapshot["results"] + len(result_events) == 3
    assert all({"id", "name", "lead_score", "distance_km"} <= set(d) for d in result_events)

    # La actividad llega en lenguaje simple y el progreso refleja la fase
    kinds = {d["kind"] for e, d in events if e == "activity"} | {a["kind"] for a in snapshot["activity"]}
    assert {"search", "cards", "result"} <= kinds
    progress = [d for e, d in events if e == "progress"]
    last_progress = progress[-1] if progress else snapshot  # si ya estaba todo al conectar, vale la foto
    assert last_progress["search"] == {"current": 1, "total": 1} and last_progress["results"] == 3


def test_sse_late_subscriber_gets_snapshot_and_finished_run_closes(make_client):
    client = make_client(n=12, delay=0.3)  # ~3.6 s: margen de sobra para conectarse a mitad de camino
    run_id = start(client)["id"]
    # Se espera al estado del servidor (no a la base): el servidor ve los resultados en su siguiente lectura
    wait_until(lambda: (client.get("/api/active").json()["active"] or {}).get("results", 0) >= 1,
               what="primer resultado visto por el servidor")
    events = read_sse(client, run_id)  # se conecta a mitad de la búsqueda
    snapshot = events[0][1]
    assert snapshot["results"] >= 1 and snapshot["activity"], "debe traer el estado y la actividad previa"
    assert events[-1][0] == "done"

    again = read_sse(client, run_id)  # búsqueda ya terminada
    assert [e for e, _ in again] == ["snapshot", "done"]
    assert again[0][1]["finished"] is True and again[0][1]["results"] == 12
    assert again[1][1]["status"] == "done"


# --------------------------------------------------------------------------- detención y fallas

def test_graceful_stop_keeps_results(make_client):
    client = make_client(n=60, delay=0.15)
    run_id = start(client)["id"]
    wait_until(lambda: len(client.get(f"/api/searches/{run_id}/results").json()) >= 2, what="2 resultados")

    assert client.post(f"/api/searches/{run_id}/stop").status_code == 202
    assert client.post(f"/api/searches/{run_id}/stop").status_code == 202  # idempotente mientras cierra
    finished = wait_finished(client, run_id)

    assert finished["status"] == "stopped"
    assert 2 <= finished["results_count"] < 60, "conserva lo encontrado y no sigue hasta el final"
    assert client.post(f"/api/searches/{run_id}/stop").status_code == 409  # ya no está en curso
    assert client.get("/api/health").json()["busy"] is False
    assert not list((Path(client.app.state.runner.runs_dir)).glob("*.stop")), "limpia el archivo de parada"


def test_stop_is_forced_when_process_does_not_respond(make_client):
    client = make_client(n=2, delay=0.05, extra=("--ignore-stop",), stop_grace_s=0.6)
    run_id = start(client)["id"]
    wait_until(lambda: len(client.get(f"/api/searches/{run_id}/results").json()) == 2, what="2 resultados")
    client.post(f"/api/searches/{run_id}/stop")
    finished = wait_finished(client, run_id)
    assert finished["status"] == "stopped" and finished["results_count"] == 2


def test_crashed_process_marks_search_as_error(make_client):
    client = make_client(extra=("--crash",))
    run_id = start(client)["id"]
    assert wait_finished(client, run_id)["status"] == "error"
    events = read_sse(client, run_id)
    assert events[-1][1]["status"] == "error"


def test_startup_closes_searches_left_running(tmp_path):
    db_path = tmp_path / "leads.db"
    with LeadDatabase(db_path) as db:
        stale = db.create_run(["x"], "zona")
    app = create_app(db_path=db_path, runs_dir=tmp_path / "r", log_dir=tmp_path / "l",
                     frontend_dir=tmp_path / "f", configure_logging=False)
    with TestClient(app) as client:
        assert client.get(f"/api/searches/{stale}").json()["status"] == "stopped"


# --------------------------------------------------------------------------- logs

def test_logs_listing_tail_and_path_traversal(make_client, tmp_path):
    logs = tmp_path / "logs"
    (logs / "runs").mkdir(parents=True)
    (logs / "api.log").write_text(
        "2026-10-13 12:00:00,000 INFO    x: todo bien\n"
        "2026-10-13 12:00:01,000 ERROR   x: se rompió\n"
        "Traceback (most recent call last):\n"
        '  File "x.py", line 1\n'
        "2026-10-13 12:00:02,000 INFO    x: sigue\n", encoding="utf-8")
    (logs / "runs" / "scrape_1.log").write_text("10:00:00 INFO    gmaps_scraper: hola\n", encoding="utf-8")
    (tmp_path / "secreto.txt").write_text("no debe verse", encoding="utf-8")
    client = make_client()

    names = {f["name"] for f in client.get("/api/logs").json()}
    assert names == {"api.log", "runs/scrape_1.log"}

    full = client.get("/api/logs/tail", params={"name": "api.log"}).json()
    assert full["total"] == 5 and len(full["lines"]) == 5
    problems = client.get("/api/logs/tail", params={"name": "api.log", "only_problems": True}).json()
    assert problems["lines"][0].endswith("se rompió") and any("Traceback" in ln for ln in problems["lines"])
    assert all("todo bien" not in ln and "sigue" not in ln for ln in problems["lines"])
    assert len(client.get("/api/logs/tail", params={"name": "api.log", "lines": 2}).json()["lines"]) == 2

    assert client.get("/api/logs/tail", params={"name": "runs/scrape_1.log"}).status_code == 200
    for bad in ("../secreto.txt", "..\\secreto.txt", "nope.log", "runs"):
        assert client.get("/api/logs/tail", params={"name": bad}).status_code == 404
