"""Cálculo del lead score comercial (0-100)."""
from gmaps_scraper.models import LeadRecord, WebsiteType

WEBSITE_POINTS = {
    WebsiteType.NONE: 50,
    WebsiteType.SOCIAL_MEDIA: 45,
    WebsiteType.AGGREGATOR: 30,
    WebsiteType.CUSTOM_DOMAIN: 0,
}


def _reviews_points(reviews_count: int) -> int:
    if reviews_count > 100:
        return 25
    if reviews_count >= 30:
        return 15
    if reviews_count >= 5:
        return 5
    return -10


def calculate_score(lead: LeadRecord) -> int:
    score = WEBSITE_POINTS[lead.website_type]
    score += _reviews_points(lead.reviews_count)
    if lead.phone:
        score += 15
    if lead.rating is not None and lead.rating > 4.0:
        score += 10
    return max(0, min(100, score))
