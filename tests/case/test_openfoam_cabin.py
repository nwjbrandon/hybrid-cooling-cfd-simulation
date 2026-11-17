"""OpenFOAM check for part 14: a periodic narrow-body cabin section in cruise."""

import shutil
from pathlib import Path

import numpy as np
import pytest

from simulation.case.run_simulation import run_simulation
from simulation.case.volume_file import read_volume
from simulation.room_source import resolve_file
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    read_summary,
    run_folder,
)

pytestmark = [
    pytest.mark.openfoam,
    pytest.mark.skipif(shutil.which("blockMesh") is None, reason="needs OpenFOAM"),
]


def test_cabin_section_forms_two_vortices(tmp_path):
    resolved = resolve_file(Path("rooms/cabin-narrow-body.yaml"))
    request = RunRequest(
        room=resolved.room,
        scenario=resolved.find_scenario("cruise").scenario,
        mesh="coarse",
    )
    status = create_run(request, tmp_path)
    folder = run_folder(status.id, tmp_path)
    run_simulation(folder, cores=2)
    assert read_status(folder).state == "succeeded", read_status(folder).error
    summary = read_summary(folder)
    assert abs(summary["energy"]["error_pct"]) <= 1.5  # at cabin density
    assert summary["cabin"]["density_kg_m3"] == pytest.approx(0.885, abs=0.01)
    assert len(summary["cabin"]["seats"]) == 24
    # The slot jets drive one vortex each side: opposite x-vorticity, averaged
    # along the periodic section.
    volume = read_volume(folder / "volume.bin.gz")
    nx, ny, nz = volume.shape
    velocity = volume.velocity.reshape(nz, ny, nx, 3)
    yc = (volume.y[1:] + volume.y[:-1]) / 2
    zc = (volume.z[1:] + volume.z[:-1]) / 2
    with np.errstate(invalid="ignore"):
        uy = np.nanmean(velocity[..., 1], axis=2)
        uz = np.nanmean(velocity[..., 2], axis=2)
    vorticity = np.gradient(uz, yc, axis=1) - np.gradient(uy, zc, axis=0)
    left = np.nanmean(vorticity[:, : ny // 2])
    right = np.nanmean(vorticity[:, ny // 2 :])
    assert left * right < 0
