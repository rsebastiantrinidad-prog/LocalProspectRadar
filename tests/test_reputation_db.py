import pandas as pd
import pytest

from gmaps_scraper.core.grid import GeoPoint, bbox_from_center, haversine_km
from gmaps_scraper.models import LeadRecord, Reputation, SampleReview, WebsiteType
from gmaps_scraper.storage.database import LeadDatabase, export_leads


def lead(id_, score=90, category="veterinarias"):
    return LeadRecord(id=id_, name=f"N{id_}", query_category=category, website_type=WebsiteType.NONE, lead_score=score)


def test_reputation_is_stored_and_attached_to_results_and_prospects(tmp_path):
    rep = Reputation(
        stars={1: 20, 2: 5, 3: 5, 4: 20, 5: 50}, topics=[("teléfono", 12)],
        reviews=[SampleReview(stars=1, date="Hace 2 meses", text="Nunca atienden", owner_replied=False)],
    )
    with LeadDatabase(tmp_path / "leads.db") as db:
        run = db.create_run(["veterinarias"], "zona")
        db.save_reputation("a", rep)
        db.add_result(run, lead("a", 90))
        db.add_result(run, lead("b", 80))  # sin reputación leída

        by_id = {r["id"]: r for r in db.run_results(run)}
        pub = by_id["a"]["reputation"]
        assert pub["stars"] == {"1": 20, "2": 5, "3": 5, "4": 20, "5": 50} and pub["total"] == 100
        assert pub["negative_ratio"] == 0.25 and pub["positive_ratio"] == 0.7
        assert pub["topics"] == [{"topic": "teléfono", "count": 12}]
        assert pub["reviews"][0]["text"] == "Nunca atienden" and "name" not in pub["reviews"][0]
        assert by_id["b"]["reputation"] is None

        # el progreso en vivo (new_run_results) también la trae, y se actualiza si se vuelve a leer
        assert db.new_run_results(run, 0)[0]["reputation"]["total"] == 100
        db.save_reputation("a", Reputation(stars={5: 10}))
        assert db.run_results(run)[0]["reputation"]["total"] == 10

        # y la misma reputación acompaña al negocio en Mis prospectos
        db.save_results(run, ["a"])
        assert db.query_leads()[0]["reputation"]["total"] == 10
        assert list(db.get_reputations(["a", "b", "zzz"])) == ["a"]


def test_get_reputations_handles_more_ids_than_the_sqlite_parameter_limit(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_reputation("x0", Reputation(stars={5: 1}))
        ids = [f"x{i}" for i in range(1200)]
        assert list(db.get_reputations(ids)) == ["x0"]


def test_exports_include_flattened_reputation_columns(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        run = db.create_run(["x"], "zona")
        db.save_reputation("a", Reputation(stars={1: 30, 5: 70}, topics=[("secretaría", 9)]))
        db.add_result(run, lead("a", 90))
        db.add_result(run, lead("b", 80))
        rows = db.run_results(run)
    df = pd.read_csv(export_leads(rows, tmp_path / "out.csv"))
    first = df[df["id"] == "a"].iloc[0]
    assert first["resenas_1_estrellas"] == 30 and first["ratio_quejas"] == 0.3 and first["ratio_recomendacion"] == 0.7
    assert "secretaría (9)" in first["temas"]
    assert pd.isna(df[df["id"] == "b"].iloc[0]["ratio_quejas"])


def test_bbox_from_center_is_a_centered_square_of_the_requested_side():
    min_lat, max_lat, min_lon, max_lon = bbox_from_center(-31.4135, -64.1811, 2.0)
    assert (min_lat + max_lat) / 2 == pytest.approx(-31.4135, abs=1e-5)
    assert (min_lon + max_lon) / 2 == pytest.approx(-64.1811, abs=1e-5)
    height = haversine_km(GeoPoint(min_lat, -64.1811), GeoPoint(max_lat, -64.1811))
    width = haversine_km(GeoPoint(-31.4135, min_lon), GeoPoint(-31.4135, max_lon))
    assert height == pytest.approx(2.0, abs=0.02) and width == pytest.approx(2.0, abs=0.02)
    with pytest.raises(ValueError):
        bbox_from_center(0, 0, 0)
