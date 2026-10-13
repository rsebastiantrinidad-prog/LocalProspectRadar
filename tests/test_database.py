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
