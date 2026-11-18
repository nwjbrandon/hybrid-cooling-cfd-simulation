"""OpenFOAM check for part 08, level C: two rooms joined into one case."""

import shutil

import pytest

from simulation.case.run_simulation import patch_sizes, run_simulation
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    read_summary,
    run_folder,
)
from simulation.terminal import load_terminal
from simulation.terminal_case import terminal_room
from tests.test_terminal_network import two_rooms

pytestmark = [
    pytest.mark.openfoam,
    pytest.mark.skipif(shutil.which("blockMesh") is None, reason="needs OpenFOAM"),
]


def test_two_rooms_run_as_one_case(tmp_path):
    """The shared wall is a baffle with a gap at the door; each room is reported."""
    library = tmp_path / "rooms"
    library.mkdir()
    terminal = load_terminal(two_rooms(library), library=library)
    room = terminal_room(terminal)
    assert len(room.partitions) == 1
    assert len(room.partitions[0].gaps) == 1
    runs = tmp_path / "runs"
    status = create_run(
        RunRequest(room=room, scenario=room.default_scenario(), mesh="coarse"), runs
    )
    folder = run_folder(status.id, runs)
    run_simulation(folder, cores=2)
    assert read_status(folder).state == "succeeded", read_status(folder).error
    summary = read_summary(folder)
    boundary = patch_sizes(folder / "case/constant/polyMesh/boundary")
    assert boundary.get("baffle_p0_in", 0) > 0  # the wall beside the door
    regions = summary["regions"]
    assert set(regions) == {"a", "b"}
    assert regions["a"]["air_c"] < regions["b"]["air_c"]  # a's supply is colder
    assert abs(summary["energy"]["error_pct"]) <= 3
    assert summary["solver"]["openfoam"]
    assert summary["convergence"]["speed_limited_cells"] == 0


def test_stacked_rooms_run_as_one_case(tmp_path):
    """A room over a room and a well beside both: a floor between, each reported."""
    from tests.test_terminal_levels import stacked_rooms

    library = tmp_path / "rooms"
    library.mkdir()
    terminal = load_terminal(stacked_rooms(library), library=library)
    room = terminal_room(terminal)
    runs = tmp_path / "runs"
    status = create_run(
        RunRequest(room=room, scenario=room.default_scenario(), mesh="coarse"), runs
    )
    folder = run_folder(status.id, runs)
    run_simulation(folder, cores=2)
    assert read_status(folder).state == "succeeded", read_status(folder).error
    summary = read_summary(folder)
    boundary = patch_sizes(folder / "case/constant/polyMesh/boundary")
    assert boundary.get("baffle_p0_in", 0) > 0
    assert boundary.get("baffle_p1_in", 0) > 0
    regions = summary["regions"]
    assert set(regions) == {"low", "high", "well"}
    assert abs(summary["energy"]["error_pct"]) <= 3
    assert summary["convergence"]["speed_limited_cells"] == 0
