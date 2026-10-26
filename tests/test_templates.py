"""Mensajes guardados de cada lista: crear, editar, ordenar, borrar y copiar de otra lista."""
import pytest

from gmaps_scraper.storage.database import LeadDatabase
from tests.test_api import make_client  # noqa: F401  (fixture)

PRIMERO = "Hola {nombre}! Vi que tus clientes destacan la atención.\n¿Te muestro una idea? Es sin costo."


def names(db: LeadDatabase, list_id: int) -> list[str]:
    return [t["name"] for t in db.templates(list_id)]


def test_create_edit_reorder_and_delete(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        first = db.create_template(general, "  Primer   contacto ", PRIMERO)
        assert (first["name"], first["channel"], first["subject"], first["body"]) == ("Primer contacto", "whatsapp", None, PRIMERO)
        mail = db.create_template(general, "Propuesta por mail", "Te paso la propuesta: {propuesta}", "email", "Propuesta para {nombre}")
        assert names(db, general) == ["Primer contacto", "Propuesta por mail"]
        assert db.lists()[0]["templates"][1]["subject"] == "Propuesta para {nombre}", "viajan con la lista"

        edited = db.update_template(general, mail["id"], channel="both", subject="")
        assert (edited["channel"], edited["subject"], edited["body"], edited["updated_at"] is not None) == (
            "both", None, "Te paso la propuesta: {propuesta}", True)

        db.reorder_templates(general, [mail["id"], first["id"]])
        assert names(db, general) == ["Propuesta por mail", "Primer contacto"]
        with pytest.raises(ValueError, match="todos los mensajes"):
            db.reorder_templates(general, [mail["id"]])

        db.delete_template(general, mail["id"])
        assert names(db, general) == ["Primer contacto"]
        with pytest.raises(LookupError):
            db.delete_template(general, mail["id"])


def test_validation(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        for kwargs, error in ((dict(name=" ", body="x"), "nombre"), (dict(name="x", body="  "), "vacío"),
                              (dict(name="x", body="x" * 4001), "muy largo"), (dict(name="x", body="x", channel="fax"), "Canal")):
            with pytest.raises(ValueError, match=error):
                db.create_template(general, **kwargs)
        with pytest.raises(LookupError):
            db.create_template(999, "x", "y")
        for i in range(20):
            db.create_template(general, f"m{i}", "texto")
        with pytest.raises(ValueError, match="Hasta 20"):
            db.create_template(general, "uno más", "texto")


def test_copy_from_another_list_skips_identical_and_renames_clashes(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        general = db.default_list_id()
        norte = db.create_list("Norte")["id"]
        a = db.create_template(general, "Primer contacto", PRIMERO)
        db.create_template(general, "Recordatorio", "¿Pudiste ver lo que te mandé, {nombre}?")
        db.create_template(general, "Cierre", "Último mensaje, prometo no insistir.", "both", "Gracias {nombre}")
        db.create_template(norte, "Primer contacto", PRIMERO)            # igual: se saltea
        db.create_template(norte, "Recordatorio", "Otro texto")          # mismo nombre, otro texto: "(2)"

        assert db.copy_templates(norte, general) == {"copied": 2, "skipped": 1}
        assert names(db, norte) == ["Primer contacto", "Recordatorio", "Recordatorio (2)", "Cierre"]
        cierre = db.templates(norte)[-1]
        assert (cierre["channel"], cierre["subject"]) == ("both", "Gracias {nombre}")
        assert names(db, general) == ["Primer contacto", "Recordatorio", "Cierre"], "el origen no cambia"

        sur = db.create_list("Sur")["id"]
        assert db.copy_templates(sur, general, [a["id"]]) == {"copied": 1, "skipped": 0}, "solo los elegidos"
        assert names(db, sur) == ["Primer contacto"]
        with pytest.raises(ValueError, match="otra lista"):
            db.copy_templates(sur, sur)
        with pytest.raises(LookupError):
            db.copy_templates(sur, 999)


def test_deleting_a_list_deletes_its_templates_and_the_description_can_be_longer(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        norte = db.create_list("Norte", "x" * 1200)
        assert len(norte["description"]) == 1000
        db.create_template(norte["id"], "Primer contacto", PRIMERO)
        db.delete_list(norte["id"])
        assert db.conn.execute("SELECT COUNT(*) FROM list_templates").fetchone()[0] == 0


def test_api(make_client):
    client = make_client()
    general = client.get("/api/prospect-lists").json()[0]
    assert general["templates"] == []
    base = f"/api/prospect-lists/{general['id']}/templates"

    created = client.post(base, json={"name": "Primer contacto", "body": PRIMERO})
    assert created.status_code == 201
    first = created.json()["templates"][0]
    mail = client.post(base, json={"name": "Propuesta", "channel": "email", "subject": "Para {nombre}", "body": "{propuesta}"}).json()["templates"][1]
    assert client.post(base, json={"name": "x", "body": " "}).status_code == 422
    assert client.post(base, json={"name": "x", "channel": "fax", "body": "y"}).status_code == 422
    assert client.post("/api/prospect-lists/999/templates", json={"name": "x", "body": "y"}).status_code == 404

    patched = client.patch(f"{base}/{mail['id']}", json={"name": "Propuesta por mail"}).json()
    assert patched["templates"][1]["name"] == "Propuesta por mail" and patched["templates"][1]["subject"] == "Para {nombre}"
    assert client.patch(f"{base}/9999", json={"name": "x"}).status_code == 404

    order = client.put(f"{base}/order", json={"ids": [mail["id"], first["id"]]}).json()
    assert [t["name"] for t in order["templates"]] == ["Propuesta por mail", "Primer contacto"]

    norte = client.post("/api/prospect-lists", json={"name": "Norte"}).json()
    copied = client.post(f"/api/prospect-lists/{norte['id']}/templates/copy", json={"from_list_id": general["id"]}).json()
    assert (copied["copied"], copied["skipped"]) == (2, 0) and len(copied["list"]["templates"]) == 2
    again = client.post(f"/api/prospect-lists/{norte['id']}/templates/copy", json={"from_list_id": general["id"]}).json()
    assert (again["copied"], again["skipped"]) == (0, 2)
    assert client.post(f"/api/prospect-lists/{norte['id']}/templates/copy", json={"from_list_id": norte["id"]}).status_code == 422

    assert client.delete(f"{base}/{first['id']}").json()["templates"][0]["name"] == "Propuesta por mail"
    assert client.patch(f"/api/prospect-lists/{general['id']}", json={"description": "d" * 1000}).status_code == 200
    assert client.patch(f"/api/prospect-lists/{general['id']}", json={"description": "d" * 1001}).status_code == 422
