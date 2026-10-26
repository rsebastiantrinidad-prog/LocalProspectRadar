"""Buscar el mail en el sitio web propio de un prospecto (sin red: las páginas las sirve un doble)."""
import pytest

from gmaps_scraper.api.app import create_app
from gmaps_scraper.models import WebsiteType
from gmaps_scraper.pipeline.site_contacts import MAX_PAGES, SiteError, _check_public, find_site_contacts, http_page
from gmaps_scraper.storage.database import LeadDatabase
from tests.test_lists import row

HOME = """<html><head><title>Ferretería Sur</title>
<script type="application/ld+json">{"@type": "HardwareStore", "email": "mailto:ventas@ferresur.com.ar"}</script>
<script>var x = "tracking@sentry.io";</script></head>
<body>
  <header><img src="logo@2x.png"><a href="/">Inicio</a> <a href="/contacto">Contacto</a> <a href="/quienes-somos/">Nosotros</a>
  <a href="/productos">Productos</a> <a href="https://otro-sitio.com/contacto">Proveedor</a></header>
  <p>Precio: $ 12.500 · CUIT 30-71234567-8 · Llamanos al 0351 444-1111</p>
  <a href="mailto:Info@FerreSur.com.ar?subject=Consulta">Escribinos</a>
  <a href="https://www.facebook.com/sharer/sharer.php?u=x">Compartir</a>
  <a href="https://www.instagram.com/ferresur/">Instagram</a>
  <a href="https://wa.me/5493515550000?text=Hola">WhatsApp</a>
</body></html>"""
CONTACT = """<html><body><h1>Contacto</h1>
<p>Escribinos a administracion [at] ferresur [dot] com.ar o a info@ferresur.com.ar</p>
<a href="tel:+54 351 444-1111">Llamar</a> <a href="tel:03515550000">Celular</a>
<a href="https://facebook.com/ferresur.cba">Facebook</a> <p>Formulario: nombre@dominio.com</p>
</body></html>"""
ABOUT = "<html><body><p>Somos una empresa familiar.</p></body></html>"


def fake_site(pages: dict, robots: str | None = None, calls: list | None = None):
    def fetch(url: str):
        if calls is not None:
            calls.append(url)
        if url.endswith("/robots.txt"):
            if robots is None:
                raise OSError("sin robots")
            return url, robots
        key = url.rstrip("/")
        if key not in pages:
            raise OSError("no responde")
        return url, pages[key]
    return fetch


SITE = {"https://ferresur.com.ar": HOME, "https://ferresur.com.ar/contacto": CONTACT,
        "https://ferresur.com.ar/quienes-somos": ABOUT}


def pairs(result):
    return [(c["kind"], c["value"]) for c in result["contacts"]]


def test_reads_the_home_and_the_contact_pages_of_the_same_site():
    calls: list = []
    result = find_site_contacts("ferresur.com.ar", fake_site(SITE, calls=calls))
    assert result["url"] == "https://ferresur.com.ar" and result["pages"] == 3
    assert pairs(result) == [
        ("email", "info@ferresur.com.ar"), ("email", "ventas@ferresur.com.ar"), ("email", "administracion@ferresur.com.ar"),
        ("phone", "+54 351 444-1111"), ("whatsapp", "5493515550000"),
        ("instagram", "@ferresur"), ("facebook", "https://facebook.com/ferresur.cba")]
    assert not any("otro-sitio" in c or "productos" in c for c in calls), "solo páginas de contacto del mismo sitio"


def test_does_not_take_junk_mails_or_loose_numbers_from_the_text():
    values = [v for _, v in pairs(find_site_contacts("https://ferresur.com.ar", fake_site(SITE)))]
    assert not any("sentry" in v or "logo" in v or "dominio.com" in v for v in values)
    assert not any("12.500" in v or "30-71234567" in v for v in values)
    assert "0351 444-1111" not in values, "un número suelto del texto no se toma; el del enlace tel: sí"


def test_respects_robots_and_rejects_social_networks():
    with pytest.raises(SiteError, match="robots.txt"):
        find_site_contacts("https://ferresur.com.ar", fake_site(SITE, robots="User-agent: *\nDisallow: /"))
    only_home = find_site_contacts("https://ferresur.com.ar", fake_site(SITE, robots="User-agent: *\nDisallow: /contacto"))
    assert only_home["pages"] == 2, "la página prohibida se saltea"
    for social in ("https://www.facebook.com/ferresur", "instagram.com/ferresur", "https://wa.me/5493515550000"):
        with pytest.raises(SiteError, match="red social"):
            find_site_contacts(social, fake_site(SITE))


def test_a_site_that_does_not_answer_says_so():
    with pytest.raises(SiteError, match="No pude abrir"):
        find_site_contacts("https://caido.com.ar", fake_site({}))


def test_reads_at_most_a_few_pages():
    many = {"https://f.com": "".join(f'<a href="/contacto-{i}">Contacto {i}</a>' for i in range(10))}
    many.update({f"https://f.com/contacto-{i}": f"<p>c{i}@f.com</p>" for i in range(10)})
    result = find_site_contacts("https://f.com", fake_site(many))
    assert result["pages"] == MAX_PAGES and len(result["contacts"]) == MAX_PAGES - 1


def test_only_public_sites_are_read():
    for url in ("http://localhost:8000/api/prospects", "http://127.0.0.1/", "http://192.168.0.10/", "ftp://ferre.com"):
        with pytest.raises(SiteError):
            _check_public(url)
    with pytest.raises(SiteError):
        http_page("http://127.0.0.1:8000/")


# ---------------------------------------------------------------------------- API


def client_for(tmp_path, site):
    from fastapi.testclient import TestClient
    app = create_app(db_path=tmp_path / "leads.db", runs_dir=tmp_path / "runs", log_dir=tmp_path / "logs",
                     frontend_dir=tmp_path / "sin_front", configure_logging=False, web_fetch=fake_site(site))
    return TestClient(app)


def test_api_from_web_previews_and_then_imports_as_web(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        sur = row("a", "Ferretería Sur")
        sur.update(raw_website="https://ferresur.com.ar", website_type=WebsiteType.CUSTOM_DOMAIN.value)
        social = row("b", "Ferretería Redes")
        social.update(raw_website="https://www.facebook.com/redes", website_type=WebsiteType.SOCIAL_MEDIA.value)
        db.save_rows([sur, social, row("c")], "x")
        db.add_contact("a", "instagram", "@ferresur")
    with client_for(tmp_path, SITE) as client:
        found = client.post("/api/prospects/a/contacts/from-web", json={}).json()
        assert found["url"] == "https://ferresur.com.ar" and found["pages"] == 3
        assert [(c["kind"], c["exists"]) for c in found["contacts"]][-2:] == [("instagram", True), ("facebook", False)]
        assert client.get("/api/prospects/a/contacts").json()[0]["kind"] == "instagram", "leer no guarda nada"

        mails = [{"kind": c["kind"], "value": c["value"]} for c in found["contacts"] if c["kind"] == "email"]
        imported = client.post("/api/prospects/a/contacts/import", json={"items": mails, "source": "web"}).json()
        assert imported["added"] == 3 and {c["source"] for c in imported["contacts"] if c["kind"] == "email"} == {"web"}

        no_site = client.post("/api/prospects/b/contacts/from-web", json={})
        assert no_site.status_code == 422 and "sitio web propio" in no_site.json()["detail"], "Facebook no cuenta como sitio propio"
        assert client.post("/api/prospects/c/contacts/from-web", json={}).status_code == 422
        other = client.post("/api/prospects/c/contacts/from-web", json={"url": "https://caido.com.ar"})
        assert other.status_code == 422 and "No pude abrir" in other.json()["detail"]
        assert client.post("/api/prospects/zzz/contacts/from-web", json={}).status_code == 404


def test_api_uses_a_website_added_by_hand(tmp_path):
    with LeadDatabase(tmp_path / "leads.db") as db:
        db.save_rows([row("c")], "x")
        db.add_contact("c", "web", "ferresur.com.ar")
    with client_for(tmp_path, SITE) as client:
        assert client.post("/api/prospects/c/contacts/from-web", json={}).json()["pages"] == 3
