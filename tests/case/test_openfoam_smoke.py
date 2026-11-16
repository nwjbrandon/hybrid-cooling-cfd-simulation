import json
import shutil

import numpy as np
import pytest

from simulation.case.run_simulation import run_simulation
from simulation.case.volume_file import read_volume
from simulation.room import Room
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    read_summary,
    run_folder,
)

pytestmark = pytest.mark.openfoam


@pytest.mark.skipif(shutil.which("blockMesh") is None, reason="needs OpenFOAM")
def test_sealed_box_balances_heat(tmp_path):
    room = Room.model_validate(
        {
            "id": "sealed-box",
            "name": "Sealed box",
            "footprint": [[0, 0], [2, 0], [2, 2], [0, 2]],
            "height_m": 2.5,
            "supplies": [
                {
                    "name": "In",
                    "centre": [0.5, 1, 2.5],
                    "size": [0.4, 0.4, 0],
                    "flow_m3_h": 180,
                    # The whole face as free area: a gentle jet, so this checks heat
                    # conservation, not how a strong jet behaves in a 2 m box.
                    "effective_area_m2": 0.16,
                }
            ],
            "returns": [
                {"name": "Out", "centre": [1.5, 1, 2.5], "size": [0.4, 0.4, 0]}
            ],
            "heat_sources": [
                {
                    "name": "Heater",
                    "kind": "equipment",
                    "centre": [1, 1, 0.3],
                    "size": [0.5, 0.5, 0.3],
                    "watts": 500,
                }
            ],
        }
    )
    status = create_run(
        RunRequest(room=room, scenario=room.default_scenario(), mesh="coarse"), tmp_path
    )
    folder = run_folder(status.id, tmp_path)
    run_simulation(folder, cores=2)
    assert read_status(folder).state == "succeeded", read_status(folder).error
    summary = read_summary(folder)
    # 500 W into 0.05 m³/s of air warms it by 500 / (1.2 x 1006 x 0.05) ≈ 8.3 K.
    # Part 10, V1: exhaust within 1 % of the analytic value. The plume in this small
    # box oscillates, so the result is averaged, and the averaged heat balance
    # scatters by a few per cent from run to run (progress.md).
    assert summary["exhaust_c"] == pytest.approx(15 + 8.28, rel=0.01)
    limit = 3 if summary["convergence"]["averaged"] else 1
    assert abs(summary["energy"]["error_pct"]) <= limit
    convergence = summary["convergence"]
    assert summary["settled"], convergence
    assert abs(convergence["mass_pct"]) <= 0.1
    assert summary["yplus"]["p50"] > 0
    assert (folder / "mesh.json.gz").exists()
    history = json.loads((folder / "history.json").read_text())
    assert len(history["monitors"]["temp_c"]) >= 4
    assert list((folder / "snapshots").glob("*.json.gz"))
    # The 3D replay: a volume per snapshot and the final result, every air cell.
    volumes = json.loads((folder / "snapshots/volumes.json").read_text())
    assert volumes
    final = read_volume(folder / "volume.bin.gz")
    finite = np.isfinite(final.temperature_c)
    assert finite.sum() == summary["cells"]
    assert 15 < np.nanmean(final.temperature_c) < 30
