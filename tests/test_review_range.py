"""Filtro por rango de reseñas: se lee desde la lista de Maps (sin abrir fichas) y se confirma con la ficha."""
import pytest

import gmaps_scraper.core.extractor as extractor
from gmaps_scraper.api.schemas import SearchIn
from gmaps_scraper.core.extractor import Card, collect_new_cards, parse_card_reviews
from gmaps_scraper.zone import RatingRange, ReviewRange


@pytest.mark.parametrize("label,expected", [
    ("4.2 estrellas 190 opiniones", 190),          # tal cual lo muestra Maps (verificado en vivo)
    ("4,6 estrellas 1.234 opiniones", 1234),       # con separador de miles: no confundir con el rating
    ("4,6 estrellas 12 345 reseñas", 12345),
    ("4.5 stars 1,234 reviews", 1234),
    ("5 estrellas 1 opinión", 1),
    ("Sin reseñas", None),
    (None, None),
])
def test_review_count_is_read_from_the_card_label(label, expected):
    assert parse_card_reviews(label) == expected


def test_review_range():
    r = ReviewRange(60, 250)
    assert r.active and r.contains(60) and r.contains(250) and not r.contains(59) and not r.contains(251)
    assert r.accepts(None), "si la lista no muestra la cantidad, se abre la ficha y se decide ahí"
    assert not ReviewRange().active and ReviewRange().contains(10 ** 6)
    assert ReviewRange(100).contains(9029) and not ReviewRange(100).contains(99)
    assert [ReviewRange(60, 250).describe(), ReviewRange(100).describe(), ReviewRange(0, 50).describe()] == [
        "60 a 250 reseñas", "100 reseñas o más", "hasta 50 reseñas"]


def test_cards_out_of_range_are_skipped_before_opening_and_more_are_searched(monkeypatch):
    feed = [Card(f"n{i}", f"https://maps/place/{i}", reviews=r) for i, r in enumerate([10, 300, 80, 1500, None, 120, 90, 5])]
    shown = {"n": 0}

    def scroll(page, target):  # la lista "carga" a medida que se pide más
        shown["n"] = min(len(feed), target)
        return shown["n"], shown["n"] >= len(feed)

    monkeypatch.setattr(extractor, "scroll_feed", scroll)
    monkeypatch.setattr(extractor, "_read_cards", lambda page: feed[:shown["n"]])
    rng = ReviewRange(60, 250)
    got = collect_new_cards(None, 3, lambda href: False, accept=lambda c: rng.accepts(c.reviews))
    assert [c.reviews for c in got] == [80, None, 120], "pide 3 en rango: sigue cargando la lista hasta juntarlos"


def test_search_sends_the_range_to_the_scraper_and_validates_it():
    zone = {"mode": "coord", "coord": "-31.42, -64.18", "radius_km": 2}
    s = SearchIn(categories=["ferreterias"], zone=zone, min_reviews=60, max_reviews=250)
    args = s.to_cli_args()
    assert args[args.index("--min-reviews") + 1] == "60" and args[args.index("--max-reviews") + 1] == "250"
    assert s.params()["min_reviews"] == 60 and s.params()["max_reviews"] == 250
    plain = SearchIn(categories=["ferreterias"], zone=zone)
    assert "--min-reviews" not in plain.to_cli_args() and "--max-reviews" not in plain.to_cli_args()
    with pytest.raises(ValueError, match="no puede ser menor"):
        SearchIn(categories=["ferreterias"], zone=zone, min_reviews=300, max_reviews=100)


def test_rating_range():
    r = RatingRange(3.5, 4.5)
    assert r.active and r.contains(3.5) and r.contains(4.5) and not r.contains(4.6) and not r.contains(3.4)
    assert not r.contains(None), "sin reseñas no tiene rating: no entra en un rango de estrellas"
    assert r.accepts(None), "si la tarjeta no muestra el rating, se abre la ficha y se decide ahí"
    assert not RatingRange().active and RatingRange().contains(None)
    assert [x.describe() for x in (r, RatingRange(4, None), RatingRange(None, 3.9))] == [
        "3,5 a 4,5 estrellas", "4 estrellas o más", "hasta 3,9 estrellas"]


def test_card_rating_comes_from_the_same_label(monkeypatch):
    class Page:
        def evaluate(self, js, sel):
            return [{"name": "Ferretería", "href": "https://maps/place/1", "rating_label": "4,2 estrellas 190 opiniones"},
                    {"name": "Nueva", "href": "https://maps/place/2", "rating_label": None}]
    cards = extractor._read_cards(Page())
    assert [(c.rating, c.reviews) for c in cards] == [(4.2, 190), (None, None)]


def test_search_sends_the_rating_range_and_validates_it():
    zone = {"mode": "coord", "coord": "-31.42, -64.18", "radius_km": 2}
    s = SearchIn(categories=["ferreterias"], zone=zone, min_rating=3.5, max_rating=4.5)
    args = s.to_cli_args()
    assert args[args.index("--min-rating") + 1] == "3.5" and args[args.index("--max-rating") + 1] == "4.5"
    assert s.params()["min_rating"] == 3.5 and s.params()["max_rating"] == 4.5
    assert "--min-rating" not in SearchIn(categories=["x"], zone=zone).to_cli_args()
    with pytest.raises(ValueError, match="máximo de estrellas"):
        SearchIn(categories=["ferreterias"], zone=zone, min_rating=4.5, max_rating=3.5)
    with pytest.raises(ValueError):
        SearchIn(categories=["ferreterias"], zone=zone, max_rating=6)
