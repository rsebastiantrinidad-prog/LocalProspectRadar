"""Contactos de un prospecto: cargarlos a mano o leerlos de un texto pegado, sin repetirlos."""
import io

import pandas as pd
import pytest

from gmaps_scraper.pipeline.contacts import clean_contact, extract_contacts
from gmaps_scraper.storage.database import LeadDatabase, leads_to_bytes
from tests.test_api import make_client  # noqa: F401  (fixture)
from tests.test_lists import row

FACEBOOK = """Detalles
Mi página trata sobre mi ejercicio profesional.
Página · Odontólogo
Blvd. Mitre 517, Córdoba, Argentina
0351 202-8082
+54 9 351 202-8082
ecoralinfo@gmail.com
endo.dorrego
Abierto ahora
Todavía sin calificar (0 opiniones)"""


def kinds(items):
    return [(c["kind"], c["value"]) for c in items]


# ---------------------------------------------------------------------------- lectura de texto


def test_reads_the_details_box_of_a_facebook_page():
    assert kinds(extract_contacts(FACEBOOK)) == [("email", "ecoralinfo@gmail.com"), ("whatsapp", "+54 9 351 202-8082")]


def test_phone_and_whatsapp_of_the_same_number_are_one_contact_and_the_address_is_not_a_phone():
    found = extract_contacts("Av. Colón 1678\n0351 555-1234\n+54 9 351 555-1234")
    assert kinds(found) == [("whatsapp", "+54 9 351 555-1234")]


def test_whatsapp_by_word_and_by_link_and_instagram_and_facebook_and_web():
    text = ("WhatsApp: 351 444 2222\nhttps://wa.me/5493515553333?text=hola\n@ferreteria.sur\n"
            "https://www.instagram.com/ferreteria.norte/?hl=es\nhttps://www.facebook.com/ferreteriaeste\n"
            "https://ferreteriaoeste.com.ar/contacto.")
    assert kinds(extract_contacts(text)) == [
        ("whatsapp", "5493515553333"), ("whatsapp", "351 444 2222"),
        ("instagram", "@ferreteria.norte"), ("instagram", "@ferreteria.sur"),
        ("facebook", "https://www.facebook.com/ferreteriaeste"), ("web", "https://ferreteriaoeste.com.ar/contacto")]


def test_ignores_what_is_not_a_contact():
    text = "CUIT 20-12345678-9 · precio 800.000 · 12/10/2026 · abierto de 9 a 12 · CP 5000 · piso 3"
    assert extract_contacts(text) == []
    assert extract_contacts("") == []


def test_mail_digits_are_not_read_as_a_phone_and_mails_are_lowercased_once():
    found = extract_contacts("Ventas2024351@Gmail.com y VENTAS2024351@gmail.com.")
    assert kinds(found) == [("email", "ventas2024351@gmail.com")]


def test_the_prospects_own_phone_is_not_suggested_again_unless_it_is_also_whatsapp():
    assert extract_contacts("Tel 0351 202-8082", known_phone="03512028082") == []
    assert kinds(extract_contacts("WhatsApp 0351 202-8082", known_phone="03512028082")) == [("whatsapp", "0351 202-8082")]


def test_clean_contact_validates_and_normalizes():
    assert clean_contact("email", "  Info@Ferre.COM ") == ("info@ferre.com", "mail:info@ferre.com")
    assert clean_contact("phone", "0351 202-8082")[1] == clean_contact("whatsapp", "+54 9 351 202-8082")[1]
    assert clean_contact("instagram", "https://instagram.com/Ferre.Sur/") == ("@ferre.sur", "ig:ferre.sur")
    assert clean_contact("web", "https://WWW.ferre.com/") [1] == clean_contact("web", "ferre.com")[1]
    for kind, value in (("email", "no es mail"), ("phone", "123"), ("instagram", "dos palabras"), ("web", "sin punto"),
                        ("email", ""), ("fax", "123456")):
        with pytest.raises(ValueError):
            clean_contact(kind, value)


# ---------------------------------------------------------------------------- base


def test_add_list_and_delete_contacts_without_repeating(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a"), row("b")], "x")
        contact, status = db.add_contact("a", "email", "  Dueno@Ferre.com ", "el dueño")
        assert status == "added" and (contact["value"], contact["label"], contact["source"]) == ("dueno@ferre.com", "el dueño", "manual") \
            or contact["value"] == "dueno@ferre.com"
        assert db.add_contact("a", "email", "dueno@ferre.com")[1] == "exists"
        db.add_contact("a", "phone", "0351 202-8082")
        _, status = db.add_contact("a", "whatsapp", "+54 9 351 202-8082", "celular")
        assert status == "upgraded", "el mismo número, ahora con WhatsApp"
        assert [(c["kind"], c["label"]) for c in db.contacts("a")] == [("email", "el dueño"), ("whatsapp", "celular")]
        assert db.contacts("b") == []

        prospects = {p["id"]: p for p in db.query_leads()}
        assert len(prospects["a"]["contacts"]) == 2 and prospects["b"]["contacts"] == []

        assert db.delete_contact("a", db.contacts("a")[0]["id"]) is True
        assert db.delete_contact("a", 9999) is False
        assert db.delete_contact("b", db.contacts("a")[0]["id"]) is False, "no se borra el de otro prospecto"
        with pytest.raises(LookupError):
            db.contacts("no-existe")
        with pytest.raises(ValueError):
            db.add_contact("a", "email", "mal")


def test_import_many_skips_what_is_already_there_and_caps_the_total(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a")], "x")
        db.add_contact("a", "email", "a@x.com")
        result = db.add_contacts("a", [{"kind": "email", "value": "a@x.com"}, {"kind": "email", "value": "b@x.com", "label": "admin"},
                                       {"kind": "phone", "value": "x"}])
        assert result == {"added": 1, "skipped": 2}
        for i in range(db.MAX_CONTACTS):
            try:
                db.add_contact("a", "email", f"m{i}@x.com")
            except ValueError as exc:
                assert "Hasta 30" in str(exc)
                break
        else:
            pytest.fail("no hay tope")


def test_contacts_go_away_with_the_prospect_and_into_the_export(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a"), row("b")], "x")
        db.add_contact("a", "email", "a@x.com")
        db.add_contact("a", "instagram", "@ferre", "tienda")
        df = pd.read_csv(io.BytesIO(leads_to_bytes(db.query_leads(), "csv")))
        a = df[df["id"] == "a"].iloc[0]
        assert a["mails"] == "a@x.com" and a["otros_contactos"] == "@ferre (tienda)"
        db.delete_leads(["a"])
        assert db.conn.execute("SELECT COUNT(*) FROM prospect_contacts").fetchone()[0] == 0


# ---------------------------------------------------------------------------- API


def test_api_parse_preview_then_import(make_client, tmp_path):
    client = make_client()
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a")], "x")
    base = "/api/prospects/a/contacts"
    assert client.get(base).json() == []

    parsed = client.post(f"{base}/parse", json={"text": FACEBOOK}).json()
    assert [(c["kind"], c["exists"]) for c in parsed] == [("email", False), ("whatsapp", False)]
    assert client.get(base).json() == [], "leer no guarda nada"

    imported = client.post(f"{base}/import", json={"items": [{k: parsed[0][k] for k in ("kind", "value")}]}).json()
    assert imported["added"] == 1 and imported["contacts"][0]["source"] == "pegado"
    again = client.post(f"{base}/parse", json={"text": FACEBOOK}).json()
    assert [c["exists"] for c in again] == [True, False]

    prospect = client.get("/api/prospects/a").json()
    assert [c["value"] for c in prospect["contacts"]] == ["ecoralinfo@gmail.com"]


def test_api_add_and_delete_one_contact(make_client, tmp_path):
    client = make_client()
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("a")], "x")
    base = "/api/prospects/a/contacts"
    created = client.post(base, json={"kind": "email", "value": "Info@Ferre.com", "label": "ventas"})
    assert created.status_code == 201 and created.json()["value"] == "info@ferre.com"
    assert client.post(base, json={"kind": "email", "value": "info@ferre.com"}).status_code == 422, "repetido"
    assert client.post(base, json={"kind": "email", "value": "mal"}).status_code == 422
    assert client.post(base, json={"kind": "fax", "value": "123456"}).status_code == 422
    assert client.post("/api/prospects/zzz/contacts", json={"kind": "email", "value": "a@b.com"}).status_code == 404
    assert client.get("/api/prospects/zzz/contacts").status_code == 404
    assert client.post("/api/prospects/zzz/contacts/parse", json={"text": "a@b.com"}).status_code == 404

    cid = created.json()["id"]
    assert client.delete(f"{base}/{cid}").json() == {"removed": 1}
    assert client.delete(f"{base}/{cid}").status_code == 404
