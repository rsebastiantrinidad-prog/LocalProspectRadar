import io
import sys
from pathlib import Path

import pandas as pd

from tests.test_api import make_client, start, wait_finished  # noqa: F401  (make_client es un fixture)


def saved_prospects(make_client, n=3):
    client = make_client(n=n)
    run = start(client, categories=["peluquerias"])
    wait_finished(client, run["id"])
    ids = [r["id"] for r in client.get(f"/api/searches/{run['id']}/results").json()]
    assert client.post(f"/api/searches/{run['id']}/save", json={"ids": ids[:2]}).json()["saved"] == 2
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

    unchanged = client.patch(f"/api/prospects/{lead}", json={"note": ""}).json()
    assert unchanged["note"] == "Llamar el lunes" and unchanged["notes_count"] == 1, "las notas son historial: no se borran así"


def test_notes_are_a_dated_history_that_can_be_edited(make_client):
    client, _, ids = saved_prospects(make_client)
    lead = ids[0]
    assert client.get(f"/api/prospects/{lead}/notes").json() == []
    first = client.post(f"/api/prospects/{lead}/notes", json={"text": "  Atendió la dueña  "})
    assert first.status_code == 201
    first = first.json()
    assert first["text"] == "Atendió la dueña" and first["created_at"] and first["updated_at"] is None
    second = client.post(f"/api/prospects/{lead}/notes", json={"text": "Pidió presupuesto de web"}).json()

    notes = client.get(f"/api/prospects/{lead}/notes").json()
    assert [n["text"] for n in notes] == ["Pidió presupuesto de web", "Atendió la dueña"], "la más nueva primero"
    card = next(p for p in client.get("/api/prospects").json() if p["id"] == lead)
    assert card["note"] == "Pidió presupuesto de web" and card["note_at"] == second["created_at"] and card["notes_count"] == 2

    # editar: conserva cuándo se escribió y registra cuándo se corrigió
    edited = client.patch(f"/api/prospects/{lead}/notes/{first['id']}", json={"text": "Atendió la dueña, Marta"}).json()
    assert edited["text"] == "Atendió la dueña, Marta" and edited["created_at"] == first["created_at"] and edited["updated_at"]
    same = client.patch(f"/api/prospects/{lead}/notes/{first['id']}", json={"text": "Atendió la dueña, Marta"}).json()
    assert same["updated_at"] == edited["updated_at"], "sin cambios no cuenta como edición"

    # validaciones
    assert client.post(f"/api/prospects/{lead}/notes", json={"text": "   "}).status_code == 422
    assert client.post("/api/prospects/no-existe/notes", json={"text": "hola"}).status_code == 404
    assert client.patch(f"/api/prospects/{ids[1]}/notes/{first['id']}", json={"text": "x"}).status_code == 404, "nota de otro prospecto"
    assert client.get("/api/prospects/no-existe/notes").status_code == 404

    # quitar el prospecto borra sus notas
    client.post("/api/prospects/remove", json={"ids": [lead]})
    assert client.get(f"/api/prospects/{lead}/notes").status_code == 404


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


def test_results_and_prospects_carry_the_prospect_score(make_client):
    client, run_id, ids = saved_prospects(make_client)
    result = client.get(f"/api/searches/{run_id}/results").json()[0]
    score = result["prospect_score"]
    assert score["quadrant"] in ("ideal", "educar", "mejora", "descartar")
    assert 0 <= score["priority"] <= 100 and score["need_reasons"] and score["propensity_reasons"]
    assert all(r["effect"] in "+-?" for r in score["propensity_reasons"])
    assert client.get("/api/prospects").json()[0]["prospect_score"]["priority"] is not None


def test_instagram_check_changes_propensity_and_can_be_cleared(make_client):
    client, _, ids = saved_prospects(make_client)
    lead = ids[0]
    before = client.patch(f"/api/prospects/{lead}", json={}).json()
    assert before["instagram"] is None
    missing = client.patch(f"/api/prospects/{lead}", json={"instagram": "no_tiene"}).json()
    active = client.patch(f"/api/prospects/{lead}", json={"instagram": "activo"}).json()
    assert active["instagram"] == "activo"
    assert active["prospect_score"]["propensity"] > missing["prospect_score"]["propensity"]
    noted = client.patch(f"/api/prospects/{lead}", json={"note": "Lo vi en Instagram"}).json()
    assert noted["instagram"] == "activo", "sin el campo, no cambia"
    assert client.patch(f"/api/prospects/{lead}", json={"instagram": ""}).json()["instagram"] is None
    assert client.patch(f"/api/prospects/{lead}", json={"instagram": "muchisimo"}).status_code == 422


def test_priority_tags_and_next_contact_from_the_board(make_client):
    client, _, ids = saved_prospects(make_client)
    lead = ids[0]
    p = client.patch(f"/api/prospects/{lead}", json={"priority": "alta", "tags": ["web", "Web", "turnos"],
                                                     "next_contact": "2026-10-23"}).json()
    assert (p["priority"], p["tags"], p["next_contact"]) == ("alta", ["web", "turnos"], "2026-10-23")
    p = client.patch(f"/api/prospects/{lead}", json={"status": "contactado"}).json()
    assert p["priority"] == "alta" and p["tags"] == ["web", "turnos"], "sin los campos, no cambian"
    p = client.patch(f"/api/prospects/{lead}", json={"priority": "", "next_contact": ""}).json()
    assert p["priority"] is None and p["next_contact"] is None and p["tags"] == ["web", "turnos"]
    assert client.patch(f"/api/prospects/{lead}", json={"priority": "urgente"}).status_code == 422
    assert client.patch(f"/api/prospects/{lead}", json={"next_contact": "23/10/2026"}).status_code == 422
    assert client.patch(f"/api/prospects/{lead}", json={"next_contact": "2026-13-45"}).status_code == 422
    assert client.patch(f"/api/prospects/{lead}", json={"tags": [f"t{i}" for i in range(9)]}).status_code == 422


def test_follow_ups_endpoint_counts_what_is_due_today(make_client):
    from datetime import date

    client, _, ids = saved_prospects(make_client)
    assert client.get("/api/prospects/follow-ups").json() == {"count": 0, "due": 0, "stale": 0, "items": []}
    client.patch(f"/api/prospects/{ids[0]}", json={"next_contact": date.today().isoformat(), "priority": "alta"})
    body = client.get("/api/prospects/follow-ups").json()
    assert body["count"] == 1 and body["due"] == 1 and body["stale"] == 0
    item = body["items"][0]
    assert item["id"] == ids[0] and item["priority"] == "alta" and item["follow_up"]["kind"] == "due"
    board = {p["id"]: p for p in client.get("/api/prospects").json()}
    assert board[ids[0]]["follow_up"]["kind"] == "due" and board[ids[1]]["follow_up"] is None


def test_get_one_prospect_does_not_shadow_export_or_follow_ups(make_client):
    client, _, ids = saved_prospects(make_client)
    assert client.get(f"/api/prospects/{ids[0]}").json()["id"] == ids[0]
    assert client.get("/api/prospects/no-existe").status_code == 404
    assert client.get("/api/prospects/export").status_code == 200
    assert client.get("/api/prospects/follow-ups").json()["count"] == 0


# --------------------------------------------------------------------------- agregar un negocio puntual

FAKE_IMPORT = Path(__file__).parent / "fake_import.py"


def import_builder(*extra):
    def builder(url, db_path, list_id=None):
        cmd = [sys.executable, str(FAKE_IMPORT), url, "--db", str(db_path), *extra]
        return cmd + ["--list-id", str(list_id)] if list_id else cmd
    return builder


def test_import_a_place_by_its_maps_link_adds_it_to_prospects(make_client):
    client = make_client(import_command_builder=import_builder())
    assert client.post("/api/prospects/import", json={"url": "no es un link"}).status_code == 422

    created = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x"})
    assert created.status_code == 201
    body = created.json()
    assert body["id"] == "import-1" and body["name"] == "Estudio Pérez y Asociados"
    assert body["status"] == "pendiente"
    assert any("Agregado a mano" in e["detail"] for e in client.get("/api/prospects/import-1/events").json())
    assert any(p["id"] == "import-1" for p in client.get("/api/prospects").json())

    # pegarlo de nuevo actualiza sus datos sin tocar el estado ni perder el historial
    client.patch("/api/prospects/import-1", json={"status": "contactado"})
    again = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x"})
    assert again.json()["status"] == "contactado"


def test_import_surfaces_the_scraper_s_own_error_message(make_client):
    client = make_client(import_command_builder=import_builder("--fail"))
    res = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x"})
    assert res.status_code == 422
    assert "Probá pegando el link" in res.json()["detail"]


def test_import_is_blocked_while_a_search_is_running(make_client):
    client = make_client(import_command_builder=import_builder(), delay=2.0)
    start(client, categories=["veterinarias"])
    res = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x"})
    assert res.status_code == 409


# --------------------------------------------------------------------------- listas


def test_lists_crud_and_moving_prospects(make_client):
    client, run_id, ids = saved_prospects(make_client)
    lists = client.get("/api/prospect-lists").json()
    assert [(l["name"], l["count"]) for l in lists] == [("General", 2)]
    general = lists[0]["id"]

    assert client.post("/api/prospect-lists", json={"name": "  "}).status_code == 422
    norte = client.post("/api/prospect-lists", json={"name": "Córdoba Norte", "description": "Ferreterías"})
    assert norte.status_code == 201
    norte = norte.json()
    assert client.post("/api/prospect-lists", json={"name": "córdoba norte"}).status_code == 422
    assert client.patch(f"/api/prospect-lists/{norte['id']}", json={"description": ""}).json()["description"] is None
    assert client.patch("/api/prospect-lists/999", json={"name": "x"}).status_code == 404

    # guardar el tercero en Norte; el primero ya estaba en General: no se muda sin pedirlo
    saved = client.post(f"/api/searches/{run_id}/save", json={"ids": [ids[0], ids[2]], "list_id": norte["id"]}).json()
    assert saved["new"] == 1 and saved["moved"] == 0 and saved["list_id"] == norte["id"]
    assert [(e["id"], e["list_name"]) for e in saved["elsewhere"]] == [(ids[0], "General")]
    saved = client.post(f"/api/searches/{run_id}/save",
                        json={"ids": [ids[0]], "list_id": norte["id"], "move_existing": True}).json()
    assert saved["moved"] == 1 and saved["elsewhere"] == []
    assert client.post(f"/api/searches/{run_id}/save", json={"ids": [ids[0]], "list_id": 999}).status_code == 422
    results = {r["id"]: r["saved_list_id"] for r in client.get(f"/api/searches/{run_id}/results").json()}
    assert results == {ids[0]: norte["id"], ids[1]: general, ids[2]: norte["id"]}

    assert {p["id"] for p in client.get("/api/prospects", params={"list_id": norte["id"]}).json()} == {ids[0], ids[2]}
    assert client.get(f"/api/prospects/{ids[0]}").json()["list_name"] == "Córdoba Norte"

    # mover a mano y borrar la lista llevando sus prospectos a General
    assert client.post("/api/prospects/move", json={"ids": [ids[2]], "list_id": general}).json() == {"moved": 1}
    assert client.post("/api/prospects/move", json={"ids": [ids[2]], "list_id": 999}).status_code == 422
    assert client.delete(f"/api/prospect-lists/{norte['id']}").status_code == 422, "tiene prospectos: hay que decidir"
    assert client.delete(f"/api/prospect-lists/{norte['id']}", params={"move_to": general}).json() == {"moved": 1, "deleted": 0}
    assert [(l["name"], l["count"]) for l in client.get("/api/prospect-lists").json()] == [("General", 3)]
    assert client.delete(f"/api/prospect-lists/{general}").status_code == 422, "la única no se borra"
    assert client.delete("/api/prospect-lists/999").status_code == 404


def test_import_and_sector_save_go_into_the_chosen_list(make_client):
    client = make_client(import_command_builder=import_builder())
    norte = client.post("/api/prospect-lists", json={"name": "Norte"}).json()["id"]
    general = client.get("/api/prospect-lists").json()[0]["id"]
    assert client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x", "list_id": 999}).status_code == 422
    created = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x", "list_id": norte}).json()
    assert created["list_id"] == norte and created["list_name"] == "Norte"
    # pegarlo de nuevo eligiendo otra lista no lo muda... salvo que se pida
    again = client.post("/api/prospects/import", json={"url": "https://maps.app.goo.gl/x", "list_id": general}).json()
    assert again["list_id"] == norte
    moved = client.post("/api/prospects/import",
                        json={"url": "https://maps.app.goo.gl/x", "list_id": general, "move_existing": True}).json()
    assert moved["list_id"] == general
