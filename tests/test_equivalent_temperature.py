import pytest

from simulation.equivalent_temperature import (
    equivalent_c,
    segments,
    sensor_surface_c,
    vote,
    zone,
)


def test_still_uniform_air_is_its_own_equivalent_temperature():
    """The definition: in still air with walls at the air temperature, Teq = Ta."""
    for air in (15.0, 24.0, 35.0):
        assert equivalent_c(air, air, 0.0) == pytest.approx(air, abs=1e-6)


def test_hot_surroundings_and_draught_move_it_as_they_should():
    base = equivalent_c(24.0, 24.0, 0.05)
    assert equivalent_c(24.0, 34.0, 0.05) > base + 3  # a sun-heated dashboard
    assert equivalent_c(24.0, 24.0, 1.0) < base - 3  # a vent on the hand
    # The sensor's flux balances at its surface temperature.
    surface = sensor_surface_c(24.0, 24.0, 0.0)
    assert 35 < surface < 50


def test_rolle_votes_and_zones():
    # Neutral equivalent temperature for the whole body: 4.704 / 0.2029 = 23.2 °C.
    assert vote("whole body", 4.704 / 0.2029) == pytest.approx(0)
    assert vote("feet", 30.0) == pytest.approx(0.129 * 30 - 3.006)
    assert zone(0.3) == "comfortable"
    assert zone(-1.2) == "tolerable"
    assert zone(2.0) == "uncomfortable"


def test_segments_add_the_whole_body():
    found = segments({"head": (26, 30, 0.3), "feet": (20, 22, 0.5)})
    assert [s.segment for s in found] == ["head", "feet", "whole body"]
    head, feet, whole = found
    assert whole.teq_c == pytest.approx((head.teq_c + feet.teq_c) / 2, abs=0.01)
