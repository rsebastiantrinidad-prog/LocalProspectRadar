from gmaps_scraper.config import DEFAULT_CATEGORIES
from gmaps_scraper.main import _normalize_categories


def test_no_categories_uses_default_list():
    assert _normalize_categories(None) == list(DEFAULT_CATEGORIES)
    assert _normalize_categories([]) == list(DEFAULT_CATEGORIES)
    assert _normalize_categories([" , "]) == list(DEFAULT_CATEGORIES)


def test_categories_split_by_comma_and_deduplicated():
    assert _normalize_categories(["peluquerias, barberias", "Peluquerias", " gimnasios "]) == [
        "peluquerias", "barberias", "gimnasios",
    ]
