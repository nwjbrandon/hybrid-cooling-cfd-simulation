import numpy as np
import pytest

from simulation.room import GlazingPanel
from simulation.solar import sun_direction, trace, transmitted_w


def box(n: int = 20, size: float = 4.0):
    lines = [np.linspace(0, size, n + 1)] * 2 + [np.linspace(0, 3, 16)]
    air = np.ones((15, n, n), dtype=bool)
    return lines, air


def skylight() -> GlazingPanel:
    return GlazingPanel(
        name="Skylight",
        corners=[(1.5, 1.5, 3.0), (2.5, 1.5, 3.0), (2.5, 2.5, 3.0), (1.5, 2.5, 3.0)],
        transmittance=0.6,
    )


def test_a_skylight_beam_lands_on_the_floor_below_it():
    """Part 15: all of incident x transmittance x area lands under the skylight."""
    lines, air = box()
    down = sun_direction(0, 90)
    result = trace([skylight()], down, 800.0, tuple(lines), air)
    assert result.entered_w == pytest.approx(800 * 0.6 * 1.0)
    assert sum(result.cells.values()) == pytest.approx(480.0)
    assert result.lost_w == 0
    nx = ny = 20
    for label in result.cells:
        k, rest = divmod(label, nx * ny)
        j, i = divmod(rest, nx)
        assert k == 0  # the floor layer
        assert 7 <= i <= 12
        assert 7 <= j <= 12


def test_slanting_sun_shifts_the_patch_and_obstacles_catch_it():
    lines, air = box()
    beam = sun_direction(90, 45)  # the sun toward +x, 45° up: the beam goes -x
    open_floor = trace([skylight()], beam, 800.0, tuple(lines), air)
    assert sum(open_floor.cells.values()) == pytest.approx(480 * np.sin(np.pi / 4))
    air[:5, :, :8] = False  # a 1 m high block on the -x side
    blocked = trace([skylight()], beam, 800.0, tuple(lines), air)
    labels = np.array(list(blocked.cells))
    assert (labels // 400).max() >= 4  # landed on top of the block, not the floor


def test_people_catch_their_share_and_the_sun_behind_lets_nothing_in():
    lines, air = box()
    person = np.zeros_like(air)
    person[:8, 8:12, 8:12] = True
    result = trace(
        [skylight()], sun_direction(0, 90), 800.0, tuple(lines), air, {"Seat 1": person}
    )
    assert result.people["Seat 1"] == pytest.approx(480 * 0.64, rel=0.05)
    up = trace([skylight()], -sun_direction(0, 90), 800.0, tuple(lines), air)
    assert up.entered_w == 0


def test_transmitted_power_follows_the_angle():
    panel = skylight()
    assert transmitted_w(panel, sun_direction(0, 30), 1000) == pytest.approx(300)
