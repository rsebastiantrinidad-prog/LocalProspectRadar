import sqlite3

from gmaps_scraper.models import LeadRecord, WebsiteType
from gmaps_scraper.storage.database import LeadDatabase, export_leads


def lead(id_, website_type, score, category="odontologos"):
    return LeadRecord(id=id_, name=f"N{id_}", query_category=category, website_type=website_type, lead_score=score)


def test_upsert_query_and_export(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead("a", WebsiteType.NONE, 90))
        db.upsert(lead("b", WebsiteType.CUSTOM_DOMAIN, 80))
        db.upsert(lead("c", WebsiteType.SOCIAL_MEDIA, 40))
        db.upsert(lead("a", WebsiteType.NONE, 95))  # upsert actualiza, no duplica

        assert [r["id"] for r in db.query_leads()] == ["a", "b", "c"]
        assert db.query_leads()[0]["lead_score"] == 95
        assert [r["id"] for r in db.query_leads(min_score=70, no_website_only=True)] == ["a"]
        assert db.query_leads(category="OTRO") == []
        assert db.stats()["total"] == 3

        rows = db.query_leads()

    for name in ("out.xlsx", "out.csv"):
        path = export_leads(rows, tmp_path / name)
        assert path.exists() and path.stat().st_size > 0


def test_search_runs_results_and_selective_save(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        run = db.create_run(["veterinarias"], "0.5 km alrededor de -31.38, -64.20", {"limit": 10})
        db.add_result(run, lead("a", WebsiteType.NONE, 90, "veterinarias"), distance_km=0.2)
        db.add_result(run, lead("b", WebsiteType.SOCIAL_MEDIA, 70, "veterinarias"), distance_km=0.4)
        db.add_result(run, lead("c", WebsiteType.CUSTOM_DOMAIN, 30, "veterinarias"), distance_km=0.1)
        db.finish_run(run, "done")

        # Los resultados no son prospectos hasta que se guardan
        assert db.stats()["total"] == 0
        results = db.run_results(run)
        assert [r["id"] for r in results] == ["a", "b", "c"]
        assert not any(r["saved"] for r in results)
        assert results[0]["distance_km"] == 0.2

        assert db.save_results(run, ["a", "b"]) == 2
        assert db.saved_ids() == {"a", "b"}
        assert {r["id"]: r["saved"] for r in db.run_results(run)} == {"a": True, "b": True, "c": False}

        # Una segunda búsqueda muestra también lo ya guardado, marcado
        run2 = db.create_run(["veterinarias"], "otra zona")
        db.add_result(run2, lead("a", WebsiteType.NONE, 90, "veterinarias"))
        assert db.run_results(run2)[0]["saved"] is True

        runs = db.list_runs()
        assert [r["id"] for r in runs] == [run2, run]
        assert runs[1]["status"] == "done" and runs[1]["results_count"] == 3
        assert runs[0]["status"] == "running"
        db.mark_stale_runs(run2)
        assert db.list_runs()[0]["status"] == "stopped"

        db.delete_leads(["b"])
        assert db.saved_ids() == {"a"}
        db.delete_run(run)
        assert db.run_results(run) == [] and len(db.list_runs()) == 1
        assert db.saved_ids() == {"a"}  # borrar la búsqueda no toca Mis prospectos


def test_search_runs_can_be_renamed(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        run = db.create_run(["ferreterias"], "2 km alrededor de -31.41, -64.18")
        assert db.get_run(run)["label"] is None

        assert db.set_run_label(run, "  Ferreterías · criterio nuevo  ")
        assert db.get_run(run)["label"] == "Ferreterías · criterio nuevo"
        assert db.list_runs()[0]["label"] == "Ferreterías · criterio nuevo"

        assert db.set_run_label(run, "   ")  # vacío = vuelve a mostrar la zona
        assert db.get_run(run)["label"] is None
        assert not db.set_run_label(99, "x")


def test_old_databases_without_the_label_column_still_work(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE search_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, finished_at TEXT,
        status TEXT NOT NULL DEFAULT 'running', categories TEXT NOT NULL, zone TEXT NOT NULL,
        params TEXT NOT NULL DEFAULT '{}')""")
    conn.execute("INSERT INTO search_runs (started_at, categories, zone) VALUES ('2026-01-01', '[]', 'vieja')")
    conn.commit()
    conn.close()
    with LeadDatabase(path) as db:
        assert db.list_runs()[0]["label"] is None
        assert db.set_run_label(1, "Ahora con nombre")
        assert db.get_run(1)["label"] == "Ahora con nombre"


def test_the_old_single_note_becomes_the_first_entry_of_the_history(tmp_path):
    import sqlite3

    from gmaps_scraper.storage.database import LeadDatabase

    path = tmp_path / "leads.db"
    with LeadDatabase(path) as db:
        db.conn.execute("INSERT INTO prospect_status (id, status, note, updated_at) VALUES ('a', 'contactado', ' Llamar el lunes ', '2026-10-01T12:00:00+00:00')")
        db.conn.execute("INSERT INTO prospect_status (id, status, note, updated_at) VALUES ('b', 'pendiente', '   ', '2026-10-02T12:00:00+00:00')")
        db.conn.commit()
    with LeadDatabase(path) as db:  # al abrir, migra
        notes = db.notes("a")
        assert [(n["text"], n["created_at"]) for n in notes] == [("Llamar el lunes", "2026-10-01T12:00:00+00:00")]
        assert db.notes("b") == []
    with LeadDatabase(path) as db:  # solo una vez
        assert len(db.notes("a")) == 1
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM prospect_status WHERE note IS NOT NULL").fetchone()[0] == 0
    conn.close()


def test_add_manual_saves_a_lead_outside_any_search_and_keeps_its_history_on_update(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        a = lead("a", WebsiteType.NONE, 90, "ferreterias")
        existed = db.add_manual(a, "Agregado a mano desde un link de Maps")
        assert existed is False
        events = db.prospect_events("a")
        assert events[0]["status"] == "pendiente" and "Agregado a mano" in events[0]["detail"]
        assert db.get_prospect("a")["status"] == "pendiente"

        db.update_prospect("a", status="contactado", note="Lo llamé")
        updated = lead("a", WebsiteType.CUSTOM_DOMAIN, 95, "ferreterias")  # se "agrega" de nuevo (datos nuevos)
        existed_again = db.add_manual(updated, "Agregado a mano desde un link de Maps")
        assert existed_again is True
        prospect = db.get_prospect("a")
        assert prospect["website_type"] == "custom_domain"  # los datos se actualizaron
        assert prospect["status"] == "contactado"  # el estado y las notas no se reinician
        assert prospect["notes_count"] == 1


def test_prospects_carry_the_text_of_every_note_for_searching(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(lead("a", WebsiteType.NONE, 90))
        db.upsert(lead("b", WebsiteType.NONE, 80))
        db.add_note("a", "Atendió la dueña")
        db.add_note("a", "Me pasó otro número: 351 555 1678")
        prospects = {p["id"]: p for p in db.query_leads()}
        assert prospects["a"]["note"] == "Me pasó otro número: 351 555 1678", "la tarjeta sigue mostrando la última"
        assert prospects["a"]["notes_text"] == "Me pasó otro número: 351 555 1678\nAtendió la dueña"
        assert prospects["b"]["notes_text"] is None
        db.edit_note("a", db.notes("a")[1]["id"], "Atendió el dueño")
        assert "Atendió el dueño" in db.get_prospect("a")["notes_text"]
