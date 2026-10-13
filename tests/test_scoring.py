import pytest

from gmaps_scraper.models import LeadRecord, WebsiteType
from gmaps_scraper.pipeline.scoring import calculate_score


def make_lead(**kwargs) -> LeadRecord:
    base = dict(id="x", name="Negocio", query_category="test", website_type=WebsiteType.NONE)
    base.update(kwargs)
    return LeadRecord(**base)


def test_max_score_is_100():
    lead = make_lead(reviews_count=250, phone="+54 11 1234-5678", rating=4.7)
    assert calculate_score(lead) == 100


def test_custom_domain_with_few_reviews_clamps_to_zero():
    lead = make_lead(website_type=WebsiteType.CUSTOM_DOMAIN, reviews_count=2)
    assert calculate_score(lead) == 0


@pytest.mark.parametrize(
    "website_type, expected",
    [
        (WebsiteType.NONE, 50 + 15),
        (WebsiteType.SOCIAL_MEDIA, 45 + 15),
        (WebsiteType.AGGREGATOR, 30 + 15),
        (WebsiteType.CUSTOM_DOMAIN, 0 + 15),
    ],
)
def test_website_base_points(website_type, expected):
    assert calculate_score(make_lead(website_type=website_type, reviews_count=30)) == expected


@pytest.mark.parametrize(
    "reviews, expected",
    [(0, 40), (4, 40), (5, 55), (29, 55), (30, 65), (100, 65), (101, 75)],
)
def test_review_brackets(reviews, expected):
    assert calculate_score(make_lead(reviews_count=reviews)) == expected


def test_rating_threshold_is_strictly_greater_than_4():
    assert calculate_score(make_lead(reviews_count=30, rating=4.0)) == 65
    assert calculate_score(make_lead(reviews_count=30, rating=4.1)) == 75


def test_phone_adds_15():
    assert calculate_score(make_lead(reviews_count=30, phone="1112345678")) == 80
