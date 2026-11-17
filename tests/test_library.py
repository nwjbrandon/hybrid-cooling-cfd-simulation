import pytest

from simulation.library import apply_model, catalogue_throw_m, find_item, library


def test_every_library_item_loads_with_its_name():
    items = library()
    assert "titus-tms-600" in items["diffusers"]
    assert "office-bladeless" in items["fans"]


def test_catalogue_throw_interpolates_the_published_table():
    # Titus TMS 250 mm neck, 206 L/s: 1.5, 2.3, 4.3 m as printed
    throw = catalogue_throw_m("titus-tms-600", 206, neck_mm=250)
    assert throw == {0.8: 1.5, 0.5: 2.3, 0.3: 4.3}
    midway = catalogue_throw_m("titus-tms-600", 193, neck_mm=250)
    assert 1.3 < midway[0.8] < 1.5
    with pytest.raises(ValueError, match="outside"):
        catalogue_throw_m("titus-tms-600", 5000, neck_mm=250)
    with pytest.raises(ValueError, match="no throw table"):
        catalogue_throw_m("trox-dlq-600", 300)


def test_room_values_win_over_the_library():
    merged = apply_model("diffusers", {"model": "trox-dlq-600", "flow_m3_h": 900})
    assert merged["effective_area_m2"] == 0.11
    assert merged["kind"] == "ceiling_4way"
    own = apply_model("diffusers", {"model": "trox-dlq-600", "effective_area_m2": 0.09})
    assert own["effective_area_m2"] == 0.09
    # A missing catalogue value isn't filled in
    assert "effective_area_m2" not in apply_model(
        "diffusers", {"model": "titus-tms-600"}
    )


def test_unknown_model_lists_what_exists():
    with pytest.raises(KeyError, match="titus-tms-600"):
        find_item("diffusers", "nope")
