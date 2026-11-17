import numpy as np
import pytest

from simulation.throw_test import throw_room, throws_from_speeds


def test_throw_is_where_the_fastest_speed_crosses_each_velocity():
    distance = np.array([0.2, 1.0, 2.0, 3.0, 4.0])
    speed = np.array([5.0, 1.0, 0.6, 0.4, 0.2])
    throws = throws_from_speeds(distance, speed, [0.8, 0.5, 0.1], start_m=0.3)
    assert throws[0.8] == pytest.approx(1.5)
    assert throws[0.5] == pytest.approx(2.5)
    assert throws[0.1] is None


def test_throw_room_is_big_enough_and_heat_free():
    room = throw_room("titus-tms-600", 257, neck_mm=250)
    width = room.footprint[1][0]
    assert width / 2 >= 5.3 + 3  # longest catalogue throw at 257 L/s, plus 3 m
    assert room.supplies[0].kind == "ceiling_4way"
    assert not room.heat_sources
    assert not room.people
    assert not room.external_walls
