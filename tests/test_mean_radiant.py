import pytest

from simulation.mean_radiant import mean_radiant_c


def test_internal_room_radiates_at_air(box_room):
    room = box_room.model_copy(update={"external_walls": []})
    assert mean_radiant_c(room, 33, 24) == 24


def test_external_wall_raises_radiant(box_room):
    radiant = mean_radiant_c(box_room, 33, 23)
    # 5 m² at 0.5 and 5 m² at 2.8, over 2 x 12 + 14 x 2.5 = 59 m², h_i 7.7.
    assert radiant == pytest.approx(23 + 16.5 / 7.7 * 10 / 59)
