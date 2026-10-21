"""Listas (solapas) de Mis prospectos: cada prospecto está en una sola lista y se puede mover con todo lo suyo."""
import io
import sqlite3

import pandas as pd
import pytest

from gmaps_scraper.models import LeadRecord, WebsiteType
from gmaps_scraper.storage.database import LeadDatabase, leads_to_bytes


def lead(lead_id: str, name: str = "", reviews: int = 50) -> LeadRecord:
    return LeadRecord(id=lead_id, name=name or f"Negocio {lead_id}", query_category="ferreterias",
                      website_type=WebsiteType.NONE, reviews_count=reviews)


def row(lead_id: str, name: str = "", reviews: int = 50) -> dict:
    from gmaps_scraper.storage.database import _lead_row
    return _lead_row(lead(lead_id, name, reviews))


# ---------------------------------------------------------------------------- migración


def old_database(path) -> None:
    """Una base de antes de las listas, con prospectos, estado, notas e historial."""
    with LeadDatabase(path) as db:
        db.save_rows([row("a"), row("b"), row("c")], "Guardado desde la búsqueda #1")
        db.update_prospect("a", status="contactado", note="Lo llamé")
        db.set_meta("b", priority="alta", tags=["web"])
    conn = sqlite3.connect(path)  # se le saca lo nuevo para que quede como una base vieja
    conn.execute("DROP TABLE prospect_lists")
    conn.execute("DROP INDEX idx_leads_list")
    conn.execute("ALTER TABLE leads DROP COLUMN list_id")
    conn.commit()
    conn.close()


def test_an_old_database_is_backed_up_and_everything_lands_in_general_unchanged(tmp_path):
    path = tmp_path / "leads.db"
    old_database(path)
    with LeadDatabase(path) as db:
        lists = db.lists()
        prospects = {p["id"]: p for p in db.query_leads()}
        assert [(l["name"], l["count"]) for l in lists] == [("General", 3)]
        assert lists[0]["description"] == "Los prospectos que ya tenías antes de las listas."
        assert prospects["a"]["status"] == "contactado" and prospects["a"]["notes_count"] == 1
        assert prospects["b"]["priority"] == "alta" and prospects["b"]["tags"] == ["web"]
        assert prospects["c"]["status"] == "pendiente"
        assert all(p["list_name"] == "General" for p in prospects.values())
    backups = list(tmp_path.glob("leads_backup_*_antes_de_listas.db"))
    assert len(backups) == 1
    copy = sqlite3.connect(backups[0])
    assert copy.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 3
    assert "list_id" not in {r[1] for r in copy.execute("PRAGMA table_info(leads)")}, "la copia es la base de antes"
    copy.close()

    with LeadDatabase(path) as db:  # abrirla de nuevo no duplica nada
        assert len(db.lists()) == 1
    assert len(list(tmp_path.glob("leads_backup_*"))) == 1


def test_a_new_database_starts_with_an_empty_general_list_and_no_backup(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        assert [(l["name"], l["count"], l["description"]) for l in db.lists()] == [("General", 0, None)]
    assert not list(tmp_path.glob("leads_backup_*"))


# ---------------------------------------------------------------------------- crear, editar, borrar


def test_create_and_edit_lists(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("  Córdoba   Norte ", "Ferreterías de barrio")
        assert (norte["name"], norte["description"], norte["count"]) == ("Córdoba Norte", "Ferreterías de barrio", 0)
        assert [l["name"] for l in db.lists()] == ["General", "Córdoba Norte"]
        with pytest.raises(ValueError, match="Ya hay una lista"):
            db.create_list("córdoba norte")
        with pytest.raises(ValueError, match="necesita un nombre"):
            db.create_list("   ")
        edited = db.update_list(norte["id"], name="Zona Norte", description="")
        assert (edited["name"], edited["description"]) == ("Zona Norte", None)
        assert db.update_list(norte["id"], name="Zona Norte")["name"] == "Zona Norte", "su propio nombre no choca"
        assert db.update_list(999, name="x") is None


def test_delete_a_list_moving_or_deleting_its_prospects(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        sur = db.create_list("Sur")["id"]
        db.save_rows([row("a"), row("b")], "x", norte)
        db.add_note("a", "Tiene WhatsApp")
        db.save_rows([row("c")], "x", sur)

        with pytest.raises(ValueError, match="elegí a qué lista pasan"):
            db.delete_list(norte)
        with pytest.raises(ValueError, match="otra lista"):
            db.delete_list(norte, move_to=norte)
        assert db.delete_list(norte, move_to=general) == {"moved": 2, "deleted": 0}
        a = db.get_prospect("a")
        assert a["list_id"] == general and a["notes_count"] == 1
        assert "se borró «Norte»" in db.prospect_events("a")[0]["detail"]

        assert db.delete_list(sur, delete_prospects=True) == {"moved": 0, "deleted": 1}
        assert db.get_prospect("c") is None
        with pytest.raises(ValueError, match="única lista"):
            db.delete_list(general)
        with pytest.raises(LookupError):
            db.delete_list(999)


# ---------------------------------------------------------------------------- guardar y mover


def test_saving_into_a_list_and_what_happens_with_ones_already_saved_elsewhere(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        assert db.save_to_list([row("a")], "Guardado desde la búsqueda #1")["list_id"] == general, "sin lista = la primera"
        db.update_prospect("a", status="contactado")

        report = db.save_to_list([row("a", reviews=80), row("b")], "Guardado desde la búsqueda #2", norte)
        assert report["new"] == ["b"] and report["moved"] == []
        assert report["elsewhere"] == [{"id": "a", "name": "Negocio a", "list_id": general, "list_name": "General"}]
        a = db.get_prospect("a")
        assert a["list_id"] == general, "no se muda sin pedirlo"
        assert a["reviews_count"] == 80 and a["status"] == "contactado", "se actualizan los datos, no el estado"
        assert db.get_prospect("b")["list_id"] == norte

        report = db.save_to_list([row("a")], "Guardado desde la búsqueda #3", norte, move_existing=True)
        assert report["moved"] == ["a"] and report["elsewhere"] == []
        a = db.get_prospect("a")
        assert a["list_id"] == norte and a["status"] == "contactado"
        assert db.prospect_events("a")[0]["detail"] == "Movido de la lista «General» a «Norte»"

        with pytest.raises(ValueError, match="No existe esa lista"):
            db.save_to_list([row("z")], "x", 999)


def test_move_keeps_status_notes_and_follow_up_settings(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        db.save_rows([row("a")], "x")
        db.update_prospect("a", status="propuesta", note="Le pasé precios")
        db.set_meta("a", priority="alta", next_contact="2026-11-02")
        since = db.get_prospect("a")["status_updated_at"]
        assert db.move_to_list(["a"], norte) == 1
        assert db.move_to_list(["a"], norte) == 0, "ya estaba ahí: no se registra nada"
        a = db.get_prospect("a")
        assert (a["list_id"], a["list_name"], a["status"], a["status_updated_at"]) == (norte, "Norte", "propuesta", since)
        assert (a["notes_count"], a["priority"], a["next_contact"]) == (1, "alta", "2026-11-02")
        with pytest.raises(ValueError):
            db.move_to_list(["a"], 999)


def test_filters_follow_ups_search_results_and_export_know_the_list(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        run = db.create_run(["ferreterias"], "zona")
        for i in ("a", "b", "c"):
            db.add_result(run, lead(i))
        db.save_results(run, ["a"])
        db.save_results(run, ["b"], list_id=norte)
        assert [p["id"] for p in db.query_leads(list_id=norte)] == ["b"]
        assert {r["id"]: r["saved_list_id"] for r in db.run_results(run)} == {"a": db.default_list_id(), "b": norte, "c": None}
        db.set_meta("b", next_contact="2026-01-01")  # vencida: pide seguimiento
        assert [(f["id"], f["list_name"]) for f in db.follow_ups()] == [("b", "Norte")]
        df = pd.read_csv(io.BytesIO(leads_to_bytes(db.query_leads(), "csv")))
        assert dict(zip(df["id"], df["list_name"])) == {"a": "General", "b": "Norte"}


def test_add_manual_goes_into_the_chosen_list_and_never_moves_an_existing_one(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte")["id"]
        assert db.add_manual(lead("a"), "Agregado a mano", norte) is False
        assert db.get_prospect("a")["list_id"] == norte
        assert db.add_manual(lead("a"), "Agregado a mano", db.default_list_id()) is True
        assert db.get_prospect("a")["list_id"] == norte
