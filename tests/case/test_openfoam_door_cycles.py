"""OpenFOAM check for part 05, O3: a door opened and shut in time."""

import shutil

import pytest

from simulation.case.transient_doors import run_door_cycles
from simulation.room import Room
from tests.case.test_openfoam_openings import BOX

pytestmark = [
    pytest.mark.openfoam,
    pytest.mark.skipif(shutil.which("blockMesh") is None, reason="needs OpenFOAM"),
]


def test_a_sliding_door_lets_air_in_only_while_open(tmp_path):
    door = {
        "name": "Door",
        "kind": "door_sliding",
        "centre": [1.5, 0, 1.0],
        "size": [0.9, 0, 2.0],
    }
    room = Room.model_validate(
        {"id": "door-box", "name": "Door box", **BOX, "openings": [door]}
    )
    result = run_door_cycles(
        tmp_path / "case",
        room,
        room.default_scenario(),
        "Door",
        open_s=5,
        closed_s=3,
        cycles=1,
        settle_s=10,
    )
    (cycle,) = result.cycles
    # Warm outdoor air comes in through the top of the door while it is open,
    # within a factor of three of the per-cycle formula (PR 16 found about 2x).
    assert cycle.in_m3 > 0
    assert cycle.formula_m3 / 3 < cycle.in_m3 < 3 * cycle.formula_m3
    log = (tmp_path / "case/log.solver").read_text()
    assert "Limited 1" not in log  # the speed limit never held a cell
