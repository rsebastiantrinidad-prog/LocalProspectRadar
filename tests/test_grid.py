import pytest

from gmaps_scraper.core.grid import (
    GeoPoint,
    build_search_url,
    grid_from_bbox,
    grid_from_center,
    haversine_km,
    parse_coordinate,
)

PALERMO = GeoPoint(-34.5875, -58.4250)


def test_zero_radius_returns_center():
    assert grid_from_center(PALERMO.lat, PALERMO.lon, 0) == [PALERMO]


def test_grid_points_within_radius_and_center_first():
    points = grid_from_center(PALERMO.lat, PALERMO.lon, radius_km=3, step_km=1)
    assert points[0] == PALERMO
    assert len(points) > 20
    assert all(haversine_km(PALERMO, p) <= 3.0001 for p in points)


def test_grid_spacing_is_about_step():
    points = grid_from_center(PALERMO.lat, PALERMO.lon, radius_km=1.5, step_km=1)
    neighbours = [p for p in points[1:] if haversine_km(PALERMO, p) < 1.2]
    assert neighbours
    assert all(0.95 <= haversine_km(PALERMO, p) <= 1.05 for p in neighbours)


def test_bbox_grid_stays_inside_box():
    box = (-34.60, -34.57, -58.44, -58.40)
    points = grid_from_bbox(*box, step_km=1)
    assert len(points) >= 4
    for p in points:
        assert box[0] <= p.lat <= box[1]
        assert box[2] <= p.lon <= box[3]


def test_invalid_inputs():
    with pytest.raises(ValueError):
        grid_from_center(0, 0, 1, step_km=0)
    with pytest.raises(ValueError):
        grid_from_bbox(1, 0, 0, 1)


def test_build_search_url():
    assert build_search_url("odontologos", GeoPoint(-34.5, -58.4), 15) == (
        "https://www.google.com/maps/search/odontologos/@-34.5,-58.4,15z?hl=es-419"
    )
    assert build_search_url("odontologos en Palermo") == (
        "https://www.google.com/maps/search/odontologos+en+Palermo?hl=es-419"
    )


@pytest.mark.parametrize(
    "text, expected",
    [
        ("-31.4201, -64.1888", (-31.4201, -64.1888)),
        ("-31.4201,-64.1888", (-31.4201, -64.1888)),
        ("  -31.4201   -64.1888 ", (-31.4201, -64.1888)),
        ("-31,4201 -64,1888", (-31.4201, -64.1888)),
        ("\u221231.4201, \u221264.1888", (-31.4201, -64.1888)),  # signo menos tipográfico
        ("https://www.google.com/maps/@-31.4201,-64.1888,15z", (-31.4201, -64.1888)),
        ("https://www.google.com/maps/place/X/@-31.40,-64.10,15z/data=!3d-31.4201!4d-64.1888", (-31.4201, -64.1888)),
        ("31°25'12.4\"S 64°11'19.7\"W", (-31.42011, -64.18881)),
        ("64°11'19.7\"O 31°25'12.4\"S", (-31.42011, -64.18881)),
    ],
)
def test_parse_coordinate(text, expected):
    point = parse_coordinate(text)
    assert point.lat == pytest.approx(expected[0], abs=1e-4)
    assert point.lon == pytest.approx(expected[1], abs=1e-4)


@pytest.mark.parametrize("text", ["", "hola", "-95.0, 10.0", "10.0, 200.0"])
def test_parse_coordinate_invalid(text):
    with pytest.raises(ValueError):
        parse_coordinate(text)
