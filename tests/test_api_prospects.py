import io

import pandas as pd

from tests.test_api import make_client, start, wait_finished  # noqa: F401  (make_client es un fixture)


def saved_prospects(make_client, n=3):
    client = make_client(n=n)
    run = start(client, categories=["peluquerias"])
    wait_finished(client, run["id"])
    ids = [r["id"] for r in client.get(f"/api/searches/{run['id']}/results").json()]
    assert client.post(f"/api/searches/{run['id']}/save", json={"ids": ids[:2]}).json() == {"saved": 2}
    return client, run["id"], ids


def test_saved_prospects_start_pending_with_their_origin_in_the_history(make_client):
    client, run_id, ids = saved_prospects(make_client)
    prospects = client.get("/api/prospects").json()
    assert {p["id"] for p in prospects} == set(ids[:2])
    assert all(p["status"] == "pendiente" and p["note"] is None for p in prospects)
    events = client.get(f"/api/prospects/{ids[0]}/events").json()
    assert events[0]["status"] == "pendiente" and f"búsqueda #{run_id}" in events[0]["detail"]


def test_moving_a_prospect_through_the_board_keeps_its_history(make_client):
    client, _, ids = saved_prospects(make_client)
    lead = ids[0]
    moved = client.patch(f"/api/prospects/{lead}", json={"status": "contactado"}).json()
    assert moved["status"] == "contactado" and moved["status_updated_at"]
    since = moved["status_updated_at"]

    noted = client.patch(f"/api/prospects/{lead}", json={"note": "  Llamar el lunes  "}).json()
    assert noted["note"] == "Llamar el lunes" and noted["status"] == "contactado"
    assert noted["status_updated_at"] == since, "cambiar la nota no cambia desde cuándo está en la columna"

    client.patch(f"/api/prospects/{lead}", json={"status": "propuesta"})
    client.patch(f"/api/prospects/{lead}", json={"status": "propuesta"})  # mismo estado: no suma historial
    history = [e["status"] for e in client.get(f"/api/prospects/{lead}/events").json()]
    assert history == ["propuesta", "contactado", "pendiente"]

    cleared = client.patch(f"/api/prospects/{lead}", json={"note": ""}).json()
    assert cleared["note"] is None


def test_prospect_updates_are_validated(make_client):
    client, run_id, ids = saved_prospects(make_client)
    assert client.patch(f"/api/prospects/{ids[0]}", json={"status": "ganado"}).status_code == 422
    assert client.patch("/api/prospects/no-existe", json={"status": "contactado"}).status_code == 404
    assert client.patch(f"/api/prospects/{ids[2]}", json={"status": "contactado"}).status_code == 404, "no guardado"
    assert client.get("/api/prospects/no-existe/events").status_code == 404


def test_removing_a_prospect_resets_its_tracking(make_client):
    client, run_id, ids = saved_prospects(make_client)
    client.patch(f"/api/prospects/{ids[0]}", json={"status": "rechazado", "note": "no le interesa"})
    assert client.post("/api/prospects/remove", json={"ids": [ids[0]]}).json() == {"removed": 1}
    client.post(f"/api/searches/{run_id}/save", json={"ids": [ids[0]]})
    again = next(p for p in client.get("/api/prospects").json() if p["id"] == ids[0])
    assert again["status"] == "pendiente" and again["note"] is None


def test_prospect_export_includes_status_and_note(make_client):
    client, _, ids = saved_prospects(make_client)
    client.patch(f"/api/prospects/{ids[0]}", json={"status": "cerrado", "note": "Cliente nuevo"})
    data = client.get("/api/prospects/export", params={"format": "csv"}).content
    df = pd.read_csv(io.BytesIO(data))
    row = df[df["id"] == ids[0]].iloc[0]
    assert row["status"] == "cerrado" and row["note"] == "Cliente nuevo"
