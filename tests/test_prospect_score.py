"""Puntaje de prospección: necesidad digital × propensión a comprar, con confianza y "por qué"."""
import sqlite3

from gmaps_scraper.core.extractor import parse_maps_profile
from gmaps_scraper.deep.store import DeepStore
from gmaps_scraper.models import LeadRecord, WebsiteType
from gmaps_scraper.pipeline.prospect_score import is_info_label, score_prospect
from gmaps_scraper.storage.database import LeadDatabase

FULL_PROFILE = {"hours": True, "about": True, "booking": True, "order": False, "menu": False}
EMPTY_PROFILE = {"hours": False, "about": False, "booking": False, "order": False, "menu": False}


def lead(**kw) -> dict:
    base = {"website_type": "none", "raw_website": None, "phone": "0351 15-555-1234", "reviews_count": 200,
            "rating": 4.5, "maps_profile": EMPTY_PROFILE}
    base.update(kw)
    return base


def texts(reasons: list[dict]) -> list[str]:
    return [r["text"] for r in reasons]


def test_instagram_user_without_website_is_the_ideal_client():
    s = score_prospect(lead(website_type="social_media", raw_website="https://instagram.com/barberia"))
    assert s["quadrant"] == "ideal"
    assert s["need"] >= 80 and s["propensity"] >= 70
    assert "Usa Instagram (enlazado en Maps)" in texts(s["propensity_reasons"])


def test_social_media_scores_higher_propensity_than_no_presence():
    social = score_prospect(lead(website_type="social_media", raw_website="https://instagram.com/x"))
    none = score_prospect(lead(website_type="none"))
    assert social["propensity"] > none["propensity"]
    assert none["need"] >= social["need"]  # sin nada necesita más, pero compra menos


def test_custom_website_with_complete_maps_is_low_need():
    s = score_prospect(lead(website_type="custom_domain", raw_website="https://ferreteria.com.ar", maps_profile=FULL_PROFILE))
    assert s["need"] < 50
    assert s["quadrant"] == "mejora"


def test_tiny_business_without_presence_needs_education():
    s = score_prospect(lead(reviews_count=8, phone="0351 422-1234", rating=3.2))
    assert s["quadrant"] == "educar"
    assert s["propensity"] < 50


def test_unknown_signals_do_not_count_as_zero_and_lower_confidence():
    s = score_prospect(lead(maps_profile=None))
    # sin perfil de Maps ni quejas leídas, la necesidad sale solo de la web (que es "no tiene"): 100 con poca confianza
    assert s["need"] == 100
    assert s["need_confidence"] == 0.45
    assert any(r["effect"] == "?" for r in s["need_reasons"])
    # la actividad reciente (fase 2) nunca cuenta todavía
    assert s["propensity_confidence"] <= 0.75
    assert s["need_reasons"][-1]["effect"] == "?"  # lo que no se sabe va al final


def test_priority_is_geometric_mean_so_one_low_score_drags_it_down():
    s = score_prospect(lead(website_type="custom_domain", raw_website="https://x.com", maps_profile=FULL_PROFILE,
                            reviews_count=5, phone=None, rating=3.0))
    assert s["priority"] == round((s["need"] * s["propensity"]) ** 0.5)
    assert s["priority"] < min(80, (s["need"] + s["propensity"]) / 2 + 1)


def test_manual_instagram_overrides_what_maps_shows():
    base = lead(website_type="none")
    active = score_prospect(base, instagram="activo")
    missing = score_prospect(base, instagram="no_tiene")
    unknown = score_prospect(base)
    assert active["propensity"] > unknown["propensity"] > missing["propensity"]
    assert "Instagram activo (revisado)" in texts(active["propensity_reasons"])


def test_read_complaints_feed_need_and_replies():
    pains = {"analyzed": 10, "solvable": 6, "info": 2, "replied": 4}
    s = score_prospect(lead(), pains=pains)
    assert s["need_confidence"] == 1.0
    assert "60% de sus quejas se resuelven con tecnología" in texts(s["need_reasons"])
    assert "Quejas por horarios o datos incorrectos (2)" in texts(s["need_reasons"])
    assert "Responde reseñas (40% de las negativas)" in texts(s["propensity_reasons"])


def test_too_few_read_complaints_are_ignored():
    s = score_prospect(lead(), pains={"analyzed": 2, "solvable": 2, "info": 2, "replied": 0})
    assert s["need_confidence"] == 0.65  # web + Maps


def test_visible_reviews_show_owner_replies_when_complaints_were_not_read():
    rep = {"reviews": [{"owner_replied": False}, {"owner_replied": True}, {"owner_replied": False}]}
    assert "Responde reseñas" in texts(score_prospect(lead(), reputation=rep)["propensity_reasons"])
    rep = {"reviews": [{"owner_replied": False}] * 3}
    assert "No responde sus reseñas visibles" in texts(score_prospect(lead(), reputation=rep)["propensity_reasons"])


def test_contact_by_mobile_or_whatsapp_beats_landline():
    mobile = score_prospect(lead(phone="0351 15-555-1234"))
    landline = score_prospect(lead(phone="0351 422-1234"))
    whatsapp = score_prospect(lead(phone=None, raw_website="https://wa.me/5493515551234", website_type="social_media"))
    assert mobile["propensity"] > landline["propensity"]
    assert "Celular / WhatsApp" in texts(whatsapp["propensity_reasons"])


def test_huge_chains_are_less_of_a_starter_pack():
    mid = score_prospect(lead(reviews_count=300))
    huge = score_prospect(lead(reviews_count=5000))
    assert mid["propensity"] > huge["propensity"]
    assert any("5.000 reseñas" in t for t in texts(huge["propensity_reasons"]))


def test_info_labels():
    assert is_info_label("Horarios de Google incorrectos")
    assert is_info_label("estaba cerrado en horario de atención")
    assert is_info_label("dirección mal cargada")
    assert not is_info_label("personal grosero")


# ---------------------------------------------------------------------------- perfil de Maps


def test_parse_maps_profile_reads_hours_about_and_actions():
    data = {
        "labels": ["lunes, 9 a 18, Copiar el horario de atención", "Acerca de Veterinaria Sur", "Abrir el vínculo de reserva"],
        "actions": ["action:3 Reservar un turno"],
    }
    assert parse_maps_profile(data) == {"hours": True, "about": True, "booking": True, "order": False, "menu": False}


def test_parse_maps_profile_without_labels_is_unknown():
    assert parse_maps_profile({"labels": [], "actions": []}) is None
    assert parse_maps_profile({"labels": ["Compartir"], "actions": []}) == EMPTY_PROFILE


# ---------------------------------------------------------------------------- base


def make_lead(lead_id="a", **kw) -> LeadRecord:
    data = dict(id=lead_id, name="Ferretería Sur", query_category="ferreterías", website_type=WebsiteType.NONE,
                reviews_count=120, rating=4.4, phone="0351 15-555-1234", maps_profile=EMPTY_PROFILE)
    data.update(kw)
    return LeadRecord(**data)


def test_prospects_come_with_their_score_and_maps_profile(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(make_lead())
        p = db.get_prospect("a")
    assert p["maps_profile"] == EMPTY_PROFILE
    assert p["prospect_score"]["quadrant"] in ("ideal", "educar")
    assert p["instagram"] is None


def test_instagram_signal_is_saved_and_changes_the_score(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.upsert(make_lead())
        before = db.get_prospect("a")["prospect_score"]["propensity"]
        db.set_instagram("a", "activo")
        after = db.get_prospect("a")
        db.set_instagram("a", "")
        cleared = db.get_prospect("a")
    assert after["instagram"] == "activo"
    assert after["prospect_score"]["propensity"] > before
    assert cleared["instagram"] is None


def test_pains_provider_feeds_the_score_and_failures_do_not_break_it(tmp_path):
    pains = {"a": {"analyzed": 5, "solvable": 4, "info": 1, "replied": 0}}
    with LeadDatabase(tmp_path / "leads.db", pains=lambda ids: pains) as db:
        db.upsert(make_lead())
        assert db.get_prospect("a")["prospect_score"]["need_confidence"] == 1.0

    def broken(ids):
        raise sqlite3.OperationalError("deep.db bloqueada")

    with LeadDatabase(tmp_path / "leads.db", pains=broken) as db:
        assert db.get_prospect("a")["prospect_score"]["need_confidence"] == 0.65


def test_old_databases_get_the_maps_profile_column(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE leads (id TEXT PRIMARY KEY, name TEXT NOT NULL, query_category TEXT NOT NULL, "
                 "detected_category TEXT, address TEXT, phone TEXT, raw_website TEXT, website_type TEXT NOT NULL, "
                 "rating REAL, reviews_count INTEGER NOT NULL DEFAULT 0, price_level TEXT, is_claimed INTEGER NOT NULL DEFAULT 0, "
                 "latitude REAL, longitude REAL, maps_url TEXT, lead_score INTEGER NOT NULL DEFAULT 0, scraped_at TEXT NOT NULL)")
    conn.execute("INSERT INTO leads (id, name, query_category, website_type, scraped_at) VALUES ('x', 'Vieja', 'bar', 'none', '2026-01-01')")
    conn.commit()
    conn.close()
    with LeadDatabase(path) as db:
        p = db.get_prospect("x")
        db.upsert(make_lead("y"))
        assert db.get_prospect("y")["maps_profile"] == EMPTY_PROFILE
    assert p["maps_profile"] is None
    assert p["prospect_score"]["need"] == 100  # solo la web: no tiene


# ---------------------------------------------------------------------------- quejas leídas (deep.db)


def test_deep_store_pain_signals(tmp_path):
    store = DeepStore(tmp_path / "deep.db")
    with store._conn() as conn:
        conn.execute("INSERT INTO businesses (lead_id, name, sector, updated_at) VALUES ('a', 'Vet', 'veterinarias', 'x')")
        for rid, replied in (("r1", 1), ("r2", 0), ("r3", 0)):
            conn.execute("INSERT INTO reviews (review_id, lead_id, stars, owner_replied, fetched_at) VALUES (?, 'a', 1, ?, 'x')",
                         (rid, replied))
            conn.execute("INSERT INTO analyses (review_id, version, analyzed_at) VALUES (?, 'v1', 'x')", (rid,))
        conn.execute("INSERT INTO problems (review_id, theme, label) VALUES ('r1', 2, 'espera de horas con turno')")
        conn.execute("INSERT INTO problems (review_id, theme, label) VALUES ('r1', 1, 'personal grosero')")
        conn.execute("INSERT INTO problems (review_id, theme, label) VALUES ('r2', 7, 'horarios de Maps incorrectos')")
        conn.execute("INSERT INTO problems (review_id, theme, label) VALUES ('r3', 5, 'mala atención médica')")
    assert store.pain_signals(["a", "zz"]) == {"a": {"analyzed": 3, "solvable": 2, "info": 1, "replied": 1}}
