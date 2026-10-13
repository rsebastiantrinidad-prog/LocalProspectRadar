import pytest

from gmaps_scraper.models import WebsiteType
from gmaps_scraper.pipeline.classifier import classify_website, extract_hostname, normalize_url


@pytest.mark.parametrize(
    "url, expected",
    [
        (None, WebsiteType.NONE),
        ("", WebsiteType.NONE),
        ("   ", WebsiteType.NONE),
        ("https://www.instagram.com/consultorio.dental/", WebsiteType.SOCIAL_MEDIA),
        ("instagram.com/odonto", WebsiteType.SOCIAL_MEDIA),
        ("https://m.facebook.com/pages/foo", WebsiteType.SOCIAL_MEDIA),
        ("https://wa.me/5491112345678", WebsiteType.SOCIAL_MEDIA),
        ("https://api.whatsapp.com/send?phone=5491112345678", WebsiteType.SOCIAL_MEDIA),
        ("https://linktr.ee/mi_negocio", WebsiteType.SOCIAL_MEDIA),
        ("https://beacons.ai/negocio", WebsiteType.SOCIAL_MEDIA),
        ("https://www.tiktok.com/@negocio", WebsiteType.SOCIAL_MEDIA),
        ("https://www.pedidosya.com.ar/restaurantes/buenos-aires/pizzeria", WebsiteType.AGGREGATOR),
        ("https://www.rappi.com.ar/restaurantes/123", WebsiteType.AGGREGATOR),
        ("https://www.tripadvisor.com.ar/Restaurant_Review", WebsiteType.AGGREGATOR),
        ("https://www.booking.com/hotel/ar/foo.html", WebsiteType.AGGREGATOR),
        ("https://www.consultoriodental.com.ar/", WebsiteType.CUSTOM_DOMAIN),
        ("http://odontologiapalermo.com", WebsiteType.CUSTOM_DOMAIN),
        ("https://mifacebook.com", WebsiteType.CUSTOM_DOMAIN),  # no confundir con facebook.com
        # subdominios de plataformas (casos reales de Córdoba): no son dominio propio
        ("https://barberiagoldengate.cloxsy.com/", WebsiteType.AGGREGATOR),
        ("https://peluqueriabulle.mobirisesite.com/", WebsiteType.AGGREGATOR),
        ("https://v0-cordoba-sharp-peluqueria.vercel.app/", WebsiteType.AGGREGATOR),
        ("https://lasmorales.mitiendanube.com/", WebsiteType.AGGREGATOR),
        ("https://minegocio.wixsite.com/inicio", WebsiteType.AGGREGATOR),
        ("https://sites.google.com/view/minegocio", WebsiteType.AGGREGATOR),
        ("https://www.wix.com", WebsiteType.CUSTOM_DOMAIN),  # la raíz de la plataforma no aplica
        ("https://www.mitiendanube.com.ar/", WebsiteType.CUSTOM_DOMAIN),
    ],
)
def test_classify_website(url, expected):
    assert classify_website(url) == expected


def test_unwraps_google_redirect():
    wrapped = "https://www.google.com/url?q=https://www.instagram.com/negocio/&sa=U"
    assert normalize_url(wrapped) == "https://www.instagram.com/negocio/"
    assert classify_website(wrapped) == WebsiteType.SOCIAL_MEDIA


def test_extract_hostname_strips_www():
    assert extract_hostname("https://WWW.Ejemplo.com.ar/path") == "ejemplo.com.ar"
