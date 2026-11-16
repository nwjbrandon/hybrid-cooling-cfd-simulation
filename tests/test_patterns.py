import pytest

from simulation.patterns import PatternError, expand

SQUARE = [[0, 0], [10, 0], [10, 6], [0, 6]]


def test_grid_names_and_positions():
    items = expand(
        {"grid": [4, 2], "spacing": [3, 4], "origin": [1.5, 2, 3]},
        {"flow_m3_h": 350, "size": [0.6, 0.6, 0]},
        "Diffuser",
        SQUARE,
    )
    assert len(items) == 8
    assert items[0] == {
        "flow_m3_h": 350,
        "size": [0.6, 0.6, 0],
        "name": "Diffuser 1-1",
        "centre": [1.5, 2, 3],
    }
    assert items[2]["name"] == "Diffuser 3-1"
    assert items[2]["centre"] == [7.5, 2, 3]
    assert items[-1]["name"] == "Diffuser 4-2"
    assert items[-1]["centre"] == [10.5, 6, 3]


def test_item_name_wins_over_default():
    items = expand({"line": 2, "spacing": 1}, {"name": "Lamp"}, "Heat source", SQUARE)
    assert [i["name"] for i in items] == ["Lamp 1", "Lamp 2"]


def test_line_along_a_direction():
    items = expand(
        {"line": 3, "spacing": 2, "direction": [0, 2, 0], "origin": [1, 1, 2.5]},
        {},
        "Fan",
        SQUARE,
    )
    assert [i["centre"] for i in items] == [[1, 1, 2.5], [1, 3, 2.5], [1, 5, 2.5]]


def test_rows_with_aisle():
    items = expand(
        {
            "rows": 2,
            "seats_per_row": 6,
            "row_pitch": 0.8,
            "seat_pitch": 0.5,
            "origin": [2, 1, 0.6],
            "aisle_after": 3,
        },
        {"count": 1},
        "Seat",
        SQUARE,
    )
    assert len(items) == 12
    xs = [i["centre"][0] for i in items[:6]]
    assert xs == pytest.approx([2, 2.5, 3, 4, 4.5, 5])
    assert items[6]["name"] == "Seat 2-1"
    assert items[6]["centre"][1] == pytest.approx(1.8)


@pytest.mark.parametrize("footprint", [SQUARE, SQUARE[::-1]])
def test_along_wall_spaces_evenly_and_insets_inward(footprint):
    edge = 0 if footprint is SQUARE else 2  # the y = 0 edge either way round
    items = expand(
        {"along_wall": edge, "count": 4, "z": 2.9, "inset": 0.2},
        {},
        "Grille",
        footprint,
    )
    xs = sorted(i["centre"][0] for i in items)
    assert xs == pytest.approx([1.25, 3.75, 6.25, 8.75])
    assert all(i["centre"][1] == pytest.approx(0.2) for i in items)
    assert all(i["centre"][2] == 2.9 for i in items)


def test_fill_stays_inside_the_footprint():
    l_shape = [[0, 0], [10, 0], [10, 4], [4, 4], [4, 8], [0, 8]]
    items = expand({"fill": 1, "z": 0.6}, {"count": 1}, "Person", l_shape)
    assert 50 <= len(items) <= 56
    for item in items:
        x, y, _ = item["centre"]
        assert not (x > 4 and y > 4)


def test_fill_by_spacing_in_an_area():
    items = expand({"fill": 0, "spacing": 2, "area": [[0, 0], [4, 4]]}, {}, "P", SQUARE)
    assert [i["centre"][:2] for i in items] == [[1, 1], [3, 1], [1, 3], [3, 3]]


@pytest.mark.parametrize(
    "pattern",
    [
        {},
        {"grid": [2, 2], "line": 3},
        {"grid": [2, 2]},
        {"grid": [0, 2], "spacing": [1, 1]},
        {"grid": [1.5, 2], "spacing": [1, 1]},
        {"grid": [100, 100], "spacing": [1, 1]},
        {"along_wall": 9, "count": 2},
        {"line": 2, "spacing": 1, "direction": [0, 0, 0]},
    ],
)
def test_bad_patterns_are_refused(pattern):
    with pytest.raises(PatternError):
        expand(pattern, {}, "X", SQUARE)
