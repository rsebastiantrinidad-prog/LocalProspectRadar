from unittest.mock import MagicMock

from playwright.sync_api import TimeoutError as PlaywrightTimeout

from gmaps_scraper.core.reputation import read_reputation


def test_business_without_reviews_returns_empty_reputation_without_touching_the_page():
    page = MagicMock()
    rep = read_reputation(page, reviews_count=0)
    assert rep is not None and rep.total == 0 and rep.negative_ratio is None
    page.locator.assert_not_called()  # no espera una pestaña que no existe


def test_returns_none_when_the_tab_never_appears():
    page = MagicMock()
    page.locator.return_value.filter.return_value.first.wait_for.side_effect = PlaywrightTimeout("sin pestaña")
    assert read_reputation(page, reviews_count=120) is None
    page.locator.return_value.filter.return_value.first.click.assert_not_called()


def test_reads_histogram_after_opening_the_tab():
    page = MagicMock()
    page.evaluate.return_value = {
        "hist_labels": ["5 estrellas, 90 opiniones", "1 estrellas, 10 opiniones"], "topic_labels": [], "reviews": [],
    }
    rep = read_reputation(page, reviews_count=100)
    assert rep.total == 100 and rep.negative_ratio == 0.1
    page.locator.return_value.filter.return_value.first.click.assert_called_once()
