"""Columnas del tablero propias de cada lista: colapsar es del navegador; acá, ordenar, agregar, renombrar y borrar
sin que ningún prospecto se pierda ni cambie de columna sin quedar en su historial."""
import io
import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from gmaps_scraper.storage.database import DEFAULT_STAGES, LeadDatabase, leads_to_bytes
from tests.test_api import make_client  # noqa: F401  (fixture)
from tests.test_lists import old_database, row

DEFAULT_KEYS = [s[0] for s in DEFAULT_STAGES]


def keys(db: LeadDatabase, list_id: int) -> list[str]:
    return [s["key"] for s in db.stages(list_id)]


def stage(db: LeadDatabase, list_id: int, key: str) -> dict:
    return next(s for s in db.stages(list_id) if s["key"] == key)


# ---------------------------------------------------------------------------- migración


def lists_only_database(path) -> None:
    """Una base de la primera entrega (con listas, sin columnas propias), con prospectos en dos listas."""
    with LeadDatabase(path) as db:
        norte = db.create_list("Norte")["id"]
        db.save_rows([row("a"), row("b"), row("c")], "Guardado desde la búsqueda #1")
        db.save_rows([row("d")], "Guardado desde la búsqueda #2", norte)
        db.update_prospect("a", status="contactado", note="Lo llamé")
        db.update_prospect("b", status="freezado")
        db.update_prospect("d", status="propuesta")
        db.set_meta("a", priority="alta", next_contact="2026-10-30")
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE prospect_stages")
    conn.commit()
    conn.close()


def snapshot(path) -> dict:
    conn = sqlite3.connect(path)
    out = {
        "status": conn.execute("SELECT id, status, updated_at FROM prospect_status ORDER BY id").fetchall(),
        "events": conn.execute("SELECT * FROM prospect_events ORDER BY seq").fetchall(),
        "notes": conn.execute("SELECT * FROM prospect_notes ORDER BY seq").fetchall(),
        "meta": conn.execute("SELECT * FROM prospect_meta ORDER BY id").fetchall(),
        "leads": conn.execute("SELECT id, list_id FROM leads ORDER BY id").fetchall(),
    }
    conn.close()
    return out


def test_a_database_with_lists_gets_the_usual_columns_in_every_list_and_nobody_moves(tmp_path):
    path = tmp_path / "leads.db"
    lists_only_database(path)
    before = snapshot(path)
    with LeadDatabase(path) as db:
        for current in db.lists():
            assert [s["key"] for s in current["stages"]] == DEFAULT_KEYS
            assert [s["label"] for s in current["stages"]][:3] == ["Pendiente", "Contactado", "Propuesta enviada"]
            assert [s["open"] for s in current["stages"]] == [True, True, True, False, False, False]
            assert [s["entry"] for s in current["stages"]] == [True, False, False, False, False, False]
        prospects = {p["id"]: p for p in db.query_leads()}
        assert {i: p["status"] for i, p in prospects.items()} == {
            "a": "contactado", "b": "freezado", "c": "pendiente", "d": "propuesta"}
        assert prospects["b"]["status_label"] == "Freezado"
        general = db.lists()[0]
        assert {s["key"]: s["count"] for s in general["stages"]} == {
            "pendiente": 1, "contactado": 1, "propuesta": 0, "cerrado": 0, "rechazado": 0, "freezado": 1}
    assert snapshot(path) == before, "los estados, el historial, las notas y las listas quedan idénticos"

    backups = list(tmp_path.glob("leads_backup_*_antes_de_columnas.db"))
    assert len(backups) == 1
    copy = sqlite3.connect(backups[0])
    assert "prospect_stages" not in {r[0] for r in copy.execute("SELECT name FROM sqlite_master")}
    copy.close()

    with LeadDatabase(path) as db:  # abrirla de nuevo no duplica nada
        assert all(len(l["stages"]) == 6 for l in db.lists())
    assert len(list(tmp_path.glob("leads_backup_*"))) == 1


def test_a_database_from_before_lists_is_backed_up_once_and_gets_lists_and_columns(tmp_path):
    path = tmp_path / "leads.db"
    old_database(path)
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE prospect_stages")
    conn.commit()
    conn.close()
    with LeadDatabase(path) as db:
        (general,) = db.lists()
        assert [s["key"] for s in general["stages"]] == DEFAULT_KEYS
        assert db.get_prospect("a")["status"] == "contactado"
    assert len(list(tmp_path.glob("leads_backup_*"))) == 1, "una sola copia aunque falten los dos cambios"
    assert len(list(tmp_path.glob("leads_backup_*_antes_de_listas.db"))) == 1


def test_new_lists_start_with_the_usual_columns_and_deleting_a_list_deletes_its_columns(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        assert keys(db, norte) == DEFAULT_KEYS
        db.create_stage(norte, "Reunión")
        db.delete_list(norte)
        assert db.conn.execute("SELECT COUNT(*) FROM prospect_stages WHERE list_id = ?", (norte,)).fetchone()[0] == 0
    assert not list(tmp_path.glob("leads_backup_*")), "una base nueva no necesita copia"


# ---------------------------------------------------------------------------- agregar, renombrar, ordenar


def test_add_a_column_and_move_prospects_into_it(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        db.save_rows([row("a")], "x")
        reunion = db.create_stage(general, "  Reunión   agendada ")
        assert (reunion["key"], reunion["label"], reunion["open"], reunion["entry"]) == (
            "reunion_agendada", "Reunión agendada", True, False)
        assert reunion["color"].startswith("#") and reunion["color"] not in {s[2] for s in DEFAULT_STAGES}
        assert keys(db, general)[-1] == "reunion_agendada", "va al final"

        db.update_prospect("a", status="reunion_agendada")
        a = db.get_prospect("a")
        assert (a["status"], a["status_label"]) == ("reunion_agendada", "Reunión agendada")
        assert stage(db, general, "reunion_agendada")["count"] == 1

        with pytest.raises(ValueError, match="ya tiene una columna"):
            db.create_stage(general, "reunión AGENDADA")
        with pytest.raises(ValueError, match="necesita un nombre"):
            db.create_stage(general, "   ")
        with pytest.raises(ValueError, match="Color"):
            db.create_stage(general, "Otra", color="rojo")
        with pytest.raises(LookupError):
            db.create_stage(999, "Otra")


def test_column_keys_never_repeat_inside_a_list_and_there_is_a_maximum(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        db.update_stage(general, stage(db, general, "propuesta")["id"], label="Presupuesto")
        assert db.create_stage(general, "Propuesta")["key"] == "propuesta_2", "la clave vieja sigue siendo de la otra"
        for i in range(5):  # 6 de siempre + "Propuesta" + 5 = 12
            db.create_stage(general, f"Extra {i}")
        with pytest.raises(ValueError, match="Hasta 12 columnas"):
            db.create_stage(general, "Una más")


def test_renaming_changes_only_the_name_and_prospects_stay_in_the_column(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        db.save_rows([row("a")], "x")
        db.update_prospect("a", status="contactado")
        since = db.get_prospect("a")["status_updated_at"]
        contactado = stage(db, general, "contactado")
        assert contactado["help"]
        renamed = db.update_stage(general, contactado["id"], label="Llamado", color="#ABCDEF")
        assert (renamed["key"], renamed["label"], renamed["color"], renamed["help"]) == (
            "contactado", "Llamado", "#abcdef", None)
        a = db.get_prospect("a")
        assert (a["status"], a["status_label"], a["status_updated_at"]) == ("contactado", "Llamado", since)
        with pytest.raises(ValueError, match="ya tiene una columna"):
            db.update_stage(general, contactado["id"], label="pendiente")
        assert db.update_stage(general, contactado["id"], label="llamado")["label"] == "llamado", "su propio nombre no choca"
        with pytest.raises(LookupError):
            db.update_stage(general, 9999, label="x")


def test_reordering_columns_keeps_everyone_in_place(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        db.save_rows([row("a"), row("b")], "x")
        db.update_prospect("a", status="rechazado")
        ids = [s["id"] for s in db.stages(general)]
        new_order = [ids[5], ids[0], ids[3], ids[1], ids[2], ids[4]]
        assert [s["id"] for s in db.reorder_stages(general, new_order)] == new_order
        assert keys(db, general)[:2] == ["freezado", "pendiente"]
        assert db.get_prospect("a")["status"] == "rechazado"
        assert db.get_prospect("b")["status"] == "pendiente", "la de entrada sigue siendo la de entrada aunque no sea la primera"
        db.save_rows([row("c")], "x")
        assert db.get_prospect("c")["status"] == "pendiente"
        with pytest.raises(ValueError, match="todas las columnas"):
            db.reorder_stages(general, new_order[:-1])
        with pytest.raises(ValueError, match="todas las columnas"):
            db.reorder_stages(general, [*new_order[:-1], new_order[0]])


# ---------------------------------------------------------------------------- borrar


def test_deleting_a_column_with_prospects_asks_where_they_go_and_records_it(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        db.save_rows([row("a"), row("b"), row("c")], "x")
        db.update_prospect("a", status="freezado")
        db.update_prospect("b", status="freezado")
        freezado, rechazado = stage(db, general, "freezado"), stage(db, general, "rechazado")

        with pytest.raises(ValueError, match="tiene 2 prospectos"):
            db.delete_stage(general, freezado["id"])
        with pytest.raises(ValueError, match="otra columna"):
            db.delete_stage(general, freezado["id"], move_to=freezado["id"])
        with pytest.raises(ValueError, match="misma lista"):
            db.delete_stage(general, freezado["id"], move_to=stage(db, norte, "rechazado")["id"])
        assert keys(db, general) == DEFAULT_KEYS, "nada cambió todavía"

        assert db.delete_stage(general, freezado["id"], move_to=rechazado["id"]) == {"moved": 2}
        assert "freezado" not in keys(db, general)
        assert db.get_prospect("a")["status"] == "rechazado"
        assert db.prospect_events("a")[0]["detail"] == "Se borró la columna «Freezado»: pasó a «Rechazado»"
        assert db.get_prospect("c")["status"] == "pendiente"
        assert "freezado" in keys(db, norte), "cada lista tiene las suyas"

        assert db.delete_stage(general, stage(db, general, "cerrado")["id"]) == {"moved": 0}, "vacía: se borra directo"


def test_the_entry_column_cannot_be_deleted(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        with pytest.raises(ValueError, match="columna de entrada"):
            db.delete_stage(general, stage(db, general, "pendiente")["id"])
        with pytest.raises(LookupError):
            db.delete_stage(general, 9999)


def test_a_status_from_another_list_is_rejected(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        db.create_stage(norte, "Visita")
        db.save_rows([row("a")], "x")
        with pytest.raises(ValueError, match="Estado desconocido"):
            db.update_prospect("a", status="visita", note="no debería guardarse")
        assert db.get_prospect("a")["notes_count"] == 0, "si el estado no vale, no se guarda nada"


# ---------------------------------------------------------------------------- mover entre listas


def test_moving_to_a_list_keeps_the_column_when_it_exists_there(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        db.save_rows([row("a"), row("b")], "x")
        db.update_prospect("a", status="contactado")
        since = db.get_prospect("a")["status_updated_at"]
        db.move_to_list(["a", "b"], norte)
        a, b = db.get_prospect("a"), db.get_prospect("b")
        assert (a["status"], a["status_updated_at"]) == ("contactado", since)
        assert b["status"] == "pendiente"
        assert db.prospect_events("a")[0]["detail"] == "Movido de la lista «General» a «Norte»"


def test_moving_to_a_list_without_that_column_lands_in_its_entry_column_and_says_so(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        db.update_stage(norte, stage(db, norte, "pendiente")["id"], label="Nuevos")
        db.delete_stage(norte, stage(db, norte, "freezado")["id"])
        db.save_rows([row("a")], "x")
        db.update_prospect("a", status="freezado")
        db.move_to_list(["a"], norte)
        a = db.get_prospect("a")
        assert (a["status"], a["status_label"]) == ("pendiente", "Nuevos")
        assert db.prospect_events("a")[0]["detail"] == (
            "Movido de la lista «General» a «Norte»: esa lista no tiene «Freezado», quedó en «Nuevos»")
        assert db.prospect_events("a")[0]["status"] == "pendiente"
        assert stage(db, norte, "pendiente")["count"] == 1
        assert stage(db, general, "freezado")["count"] == 0


def test_moving_matches_a_column_with_the_same_name(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        db.update_stage(general, stage(db, general, "propuesta")["id"], label="Presupuesto")
        db.delete_stage(norte, stage(db, norte, "propuesta")["id"])
        db.create_stage(norte, "presupuesto")
        db.save_rows([row("a")], "x")
        db.update_prospect("a", status="propuesta")
        db.move_to_list(["a"], norte)
        assert db.get_prospect("a")["status"] == "presupuesto"
        assert db.prospect_events("a")[0]["detail"].endswith(", a su columna «presupuesto»")


def test_a_prospect_without_saved_status_keeps_its_column_when_the_entry_columns_differ(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        # en Norte, "pendiente" deja de ser la de entrada: se crea otra y se la marca así a mano (caso raro)
        nuevos = db.create_stage(norte, "Nuevos")
        db.conn.execute("UPDATE prospect_stages SET entry = (id = ?) WHERE list_id = ?", (nuevos["id"], norte))
        db.conn.commit()
        db.save_rows([row("a")], "x")
        db.move_to_list(["a"], norte)
        assert db.get_prospect("a")["status"] == "pendiente", "no tenía fila: se guarda para que no cambie de columna"


# ---------------------------------------------------------------------------- seguimiento


def test_follow_ups_depend_on_whether_the_column_is_open(tmp_path):
    later = [datetime.now(timezone.utc)]
    with LeadDatabase(tmp_path / "leads.db", clock=lambda: later[0]) as db:
        general = db.default_list_id()
        espera = db.create_stage(general, "En espera", open_=False)
        db.save_rows([row("a"), row("b")], "x")
        db.update_prospect("a", status="contactado", note="Le escribí")
        db.update_prospect("b", status="en_espera", note="Vuelve en marzo")
        later[0] = datetime.now(timezone.utc) + timedelta(hours=50)
        assert {f["id"] for f in db.follow_ups()} == {"a"}, "la cerrada no avisa"

        db.update_stage(general, stage(db, general, "contactado")["id"], open_=False)
        db.update_stage(general, espera["id"], open_=True)
        assert {f["id"] for f in db.follow_ups()} == {"b"}


# ---------------------------------------------------------------------------- exportar


def test_export_has_the_column_name(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        db.save_rows([row("a")], "x")
        db.update_stage(general, stage(db, general, "pendiente")["id"], label="Por llamar")
        df = pd.read_csv(io.BytesIO(leads_to_bytes(db.query_leads(), "csv")))
        assert df.loc[0, "status"] == "pendiente" and df.loc[0, "status_label"] == "Por llamar"


# ---------------------------------------------------------------------------- API


def test_api_columns_crud(make_client, tmp_path):
    client = make_client()
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a"), row("b")], "x")
        db.update_prospect("a", status="freezado")
    (general,) = client.get("/api/prospect-lists").json()
    assert [s["key"] for s in general["stages"]] == DEFAULT_KEYS
    assert {s["key"]: s["count"] for s in general["stages"]}["freezado"] == 1
    base = f"/api/prospect-lists/{general['id']}/stages"

    created = client.post(base, json={"label": "Visita", "open": False})
    assert created.status_code == 201
    visita = next(s for s in created.json()["stages"] if s["key"] == "visita")
    assert visita["open"] is False and visita["position"] == 6
    assert client.post(base, json={"label": "visita"}).status_code == 422
    assert client.post(base, json={"label": "x", "color": "verde"}).status_code == 422
    assert client.post("/api/prospect-lists/999/stages", json={"label": "x"}).status_code == 404

    renamed = client.patch(f"{base}/{visita['id']}", json={"label": "Visita al local", "open": True}).json()
    visita = next(s for s in renamed["stages"] if s["id"] == visita["id"])
    assert (visita["label"], visita["open"], visita["key"]) == ("Visita al local", True, "visita")
    assert client.patch(f"{base}/9999", json={"label": "x"}).status_code == 404

    order = [s["id"] for s in renamed["stages"]][::-1]
    reordered = client.put(f"{base}/order", json={"ids": order}).json()
    assert [s["id"] for s in reordered["stages"]] == order
    assert client.put(f"{base}/order", json={"ids": order[:2]}).status_code == 422

    assert client.patch("/api/prospects/a", json={"status": "visita"}).json()["status_label"] == "Visita al local"
    assert client.patch("/api/prospects/a", json={"status": "ganado"}).status_code == 422

    freezado = next(s for s in reordered["stages"] if s["key"] == "freezado")
    assert client.delete(f"{base}/{freezado['id']}").json() == {"moved": 0}, "ya no tenía a nadie"
    res = client.delete(f"{base}/{visita['id']}")
    assert res.status_code == 422 and "elegí a qué columna" in res.json()["detail"]
    pend = next(s for s in reordered["stages"] if s["key"] == "pendiente")
    assert client.delete(f"{base}/{visita['id']}", params={"move_to": pend["id"]}).json() == {"moved": 1}
    assert client.get("/api/prospects/a").json()["status"] == "pendiente"
    assert client.delete(f"{base}/{pend['id']}").status_code == 422, "la de entrada no se borra"
