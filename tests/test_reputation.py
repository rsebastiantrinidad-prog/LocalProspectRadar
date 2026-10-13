import pytest

from gmaps_scraper.core.reputation import (
    build_reputation,
    clean_text,
    parse_histogram,
    parse_stars,
    parse_topics,
)
from gmaps_scraper.models import Reputation

NBSP = " "


def test_parse_histogram_handles_nbsp_and_thousand_separators():
    labels = [
        f"5{NBSP}estrellas, 1,025{NBSP}opiniones", "4 estrellas, 38 opiniones", "3 estrellas, 14 opiniones",
        "2 estrellas, 10 opiniones", f"1{NBSP}estrellas, 1.200{NBSP}opiniones",
        "1 estrella", "Foto de alguien", "6 estrellas, 3 opiniones",  # no son del histograma
    ]
    assert parse_histogram(labels) == {5: 1025, 4: 38, 3: 14, 2: 10, 1: 1200}


def test_parse_histogram_empty_for_business_without_reviews():
    assert parse_histogram([]) == {}


def test_parse_topics_drops_noise_and_short_words():
    labels = [
        f"Se menciona plata en 14{NBSP}opiniones", "Se menciona recepcionista en 14 opiniones",
        "Se menciona una en 11 opiniones", "Se menciona te en 6 opiniones", "Se menciona de en 3 opiniones",
        "Se menciona sandwich de milanesa en 2 opiniones", "Otra cosa",
    ]
    assert parse_topics(labels) == [("plata", 14), ("recepcionista", 14), ("sandwich de milanesa", 2)]


@pytest.mark.parametrize("label, expected", [
    (f"1{NBSP}estrella", 1), ("5 estrellas", 5), ("3 estrellas ", 3), ("0 estrellas", None), (None, None), ("hola", None),
])
def test_parse_stars(label, expected):
    assert parse_stars(label) == expected


def test_clean_text_removes_icons_and_collapses_whitespace():
    assert clean_text("  Muy   mala atención\n\n\n\nsiempre  ") == "Muy mala atención\n\nsiempre"
    assert clean_text("") is None and clean_text(None) is None and clean_text("") is None
    assert len(clean_text("x" * 5000)) == 1200


def test_build_reputation_and_ratios():
    rep = build_reputation({
        "hist_labels": ["5 estrellas, 209 opiniones", "4 estrellas, 38 opiniones", "3 estrellas, 14 opiniones",
                        "2 estrellas, 10 opiniones", "1 estrellas, 200 opiniones"],
        "topic_labels": ["Se menciona teléfono en 12 opiniones"],
        "reviews": [
            {"stars_label": "1 estrella", "date": "Hace 3 meses", "text": "La peor experiencia", "owner_replied": False},
            {"stars_label": None, "date": None, "text": None, "owner_replied": True},
        ],
    })
    assert rep.total == 471
    assert rep.negative_ratio == pytest.approx(210 / 471, abs=1e-4)
    assert rep.positive_ratio == pytest.approx(247 / 471, abs=1e-4)
    assert rep.topics == [("teléfono", 12)]
    assert rep.reviews[0].stars == 1 and rep.reviews[0].text == "La peor experiencia"
    assert rep.reviews[1].owner_replied is True

    public = rep.to_public()
    assert public["stars"] == {"1": 200, "2": 10, "3": 14, "4": 38, "5": 209}
    assert public["topics"] == [{"topic": "teléfono", "count": 12}]
    assert "author" not in str(public).lower()  # nada de datos de autores


def test_ratios_are_none_without_reviews():
    rep = Reputation()
    assert rep.total == 0 and rep.negative_ratio is None and rep.positive_ratio is None
    assert rep.to_public()["stars"] == {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}
