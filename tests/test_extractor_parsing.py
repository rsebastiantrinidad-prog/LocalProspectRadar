from gmaps_scraper.core.extractor import (
    build_raw_place,
    parse_coords,
    parse_phone,
    parse_price,
    parse_rating,
    parse_reviews,
)


def test_parse_phone_prefers_data_item_id():
    assert parse_phone("phone:tel:+541112345678", "Teléfono: 011 1234-5678", None) == "+541112345678"


def test_parse_phone_falls_back_to_aria_label_and_text():
    assert parse_phone(None, "Teléfono: 011 1234-5678", None) == "011 1234-5678"
    assert parse_phone(None, None, "011 4567-8901") == "011 4567-8901"
    assert parse_phone(None, "Teléfono", "Llamar") is None


def test_parse_rating_and_reviews():
    assert parse_rating("4,6 estrellas", None) == 4.6
    assert parse_rating(None, "4,2(1.234)") == 4.2
    assert parse_reviews("1.234 reseñas", None) == 1234
    assert parse_reviews(None, "4,2(1.234)") == 1234
    assert parse_reviews(None, None) == 0
    # formato es-419 observado en Maps: "opiniones", coma de miles y espacio no separable
    assert parse_reviews("1,035 opiniones", None) == 1035
    assert parse_reviews(None, "5.0\n(1,035)") == 1035
    assert parse_rating("5.0 estrellas ", None) == 5.0


def test_parse_price():
    assert parse_price("Precio: Moderado", "$$") == "$$"
    assert parse_price("Precio: Moderado", None) == "Moderado"


def test_parse_coords_prefers_place_coordinates():
    url = "https://www.google.com/maps/place/X/@-34.60,-58.40,15z/data=!3d-34.5801!4d-58.4202"
    assert parse_coords(url) == (-34.5801, -58.4202)
    assert parse_coords("https://www.google.com/maps/@-34.6,-58.4,15z") == (-34.6, -58.4)
    assert parse_coords(None) == (None, None)


def test_build_raw_place():
    data = {
        "name": "Dental Palermo",
        "website": "https://www.instagram.com/dentalpalermo",
        "phone_id": "phone:tel:+541112345678",
        "address_label": "Dirección: Av. Santa Fe 1234, CABA",
        "category": "Dentista",
        "rating_label": "4,8 estrellas",
        "reviews_label": "152 reseñas",
        "unclaimed": True,
    }
    place = build_raw_place(data, maps_url="https://www.google.com/maps/place/x/data=!3d-34.58!4d-58.42")
    assert place.name == "Dental Palermo"
    assert place.address == "Av. Santa Fe 1234, CABA"
    assert place.phone == "+541112345678"
    assert place.rating == 4.8
    assert place.reviews_count == 152
    assert place.is_claimed is False
    assert (place.latitude, place.longitude) == (-34.58, -58.42)


def test_build_raw_place_without_name_returns_none():
    assert build_raw_place({}, maps_url="x") is None


def test_card_in_area_uses_href_coordinates():
    from gmaps_scraper.core.extractor import Card, card_in_area
    from gmaps_scraper.core.grid import GeoPoint, haversine_km

    center = GeoPoint(-31.3835, -64.2052)
    in_area = lambda la, lo: haversine_km(center, GeoPoint(la, lo)) <= 0.5  # noqa: E731
    near = Card("Cerca", "https://www.google.com/maps/place/x/data=!3d-31.3840!4d-64.2050")
    far = Card("Lejos", "https://www.google.com/maps/place/y/data=!3d-31.4400!4d-64.1900")
    unknown = Card("Sin coords", "https://www.google.com/maps/place/z")
    assert card_in_area(near, in_area)
    assert not card_in_area(far, in_area)
    assert card_in_area(unknown, in_area)  # se valida después de abrir la ficha
    assert card_in_area(far, None)
