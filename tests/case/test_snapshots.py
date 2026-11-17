import gzip
import json

import numpy as np
import pytest

from simulation.case.slice_layers import layer_cells
from simulation.case.snapshots import (
    HISTORY_FILE,
    ProbeReader,
    SnapshotWriter,
    write_history,
)
from simulation.case.write_case import plan_case


@pytest.fixture
def plan(tmp_path, box_room):
    return plan_case(tmp_path / "case", box_room, box_room.default_scenario(), "coarse")


def test_probe_reader_reads_only_new_complete_rows(tmp_path):
    folder = tmp_path / "postProcessing/slices/0"
    folder.mkdir(parents=True)
    (folder / "T").write_text(
        "# Probe 0 (0 0 0)\n# Time\n  100  290.1  290.2\n  200  29"
    )
    (folder / "U").write_text("# Time\n  100  (0.1 0 0)  (0 0.2 0)\n")
    reader = ProbeReader(tmp_path)
    [(iteration, temperature, velocity)] = reader.read()
    assert iteration == 100
    assert temperature.tolist() == [290.1, 290.2]
    assert velocity.tolist() == [[0.1, 0, 0], [0, 0.2, 0]]
    assert reader.read() == []
    with (folder / "T").open("a") as file:
        file.write("1.5  291\n")
    with (folder / "U").open("a") as file:
        file.write("  200  (0 0 0)  (0 0 1)\n")
    [(iteration, temperature, _)] = reader.read()
    assert iteration == 200
    assert temperature.tolist() == [291.5, 291.0]
    # A restart at iteration 300 writes into a new folder, read after the first.
    restart = tmp_path / "postProcessing/slices/300"
    restart.mkdir()
    (restart / "T").write_text("# Time\n  400  292  292\n")
    (restart / "U").write_text("# Time\n  400  (0 0 0)  (0 0 0)\n")
    [(iteration, temperature, _)] = reader.read()
    assert iteration == 400


def test_snapshot_writer(tmp_path, plan):
    writer = SnapshotWriter(plan, tmp_path)
    count = len(layer_cells(plan.grid, plan.room, plan.selection.fluid))
    assert writer.probes == count
    temperature = np.full(count, 295.15)
    velocity = np.tile([0.3, 0.4, 0.0], (count, 1))
    writer.write(125, temperature, velocity)
    writer.write(250, temperature[:-1], velocity[:-1])
    assert json.loads((tmp_path / "snapshots/index.json").read_text()) == [125]
    snapshot = _read_gz(tmp_path / "snapshots/125.json.gz")
    layer = snapshot["plan"]["1.2"]
    values = [v for v in layer["temp"] if v is not None]
    assert values[0] == 22.0
    assert max(v for v in layer["speed"] if v is not None) == 0.5
    assert "uz" in snapshot["section"]["fields"]


def test_history(tmp_path, plan):
    history = np.column_stack([np.arange(10, 30, 10), [295.15, 296.15]])
    write_history(plan, tmp_path, history)
    payload = json.loads((tmp_path / HISTORY_FILE).read_text())
    assert payload["iterations"] == [10, 20]
    assert payload["outlet_c"] == [22.0, 23.0]
    assert len(payload["energy_error_pct"]) == 2
    write_history(plan, tmp_path / "missing", np.empty((0, 2)))


def _read_gz(path):
    with gzip.open(path, "rt") as file:
        return json.load(file)


def test_volume_writer_places_rows_in_the_dense_grid(tmp_path, box_room):
    import json

    from simulation.case.snapshots import VolumeWriter
    from simulation.case.volume_file import read_volume
    from simulation.case.write_case import plan_case

    plan = plan_case(tmp_path / "case", box_room, box_room.default_scenario(), "coarse")
    writer = VolumeWriter(plan, tmp_path)
    count = len(plan.volume_sampling.labels)
    temps = 273.15 + 20 + plan.grid.centres()[plan.volume_sampling.labels][:, 2]
    writer.write(250, temps, np.zeros((count, 3)))
    writer.write(300, temps[:-1], np.zeros((count - 1, 3)))  # a partial row is skipped
    assert json.loads((tmp_path / "snapshots/volumes.json").read_text()) == [250]
    volume = read_volume(tmp_path / "snapshots/250.vol.bin.gz")
    nx, ny, _ = plan.grid.counts
    label = int(plan.volume_sampling.labels[0])
    k = label // (nx * ny)
    z = plan.grid.lines(2)
    assert volume.temperature_c[label] == pytest.approx(
        20 + (z[k] + z[k + 1]) / 2, abs=0.01
    )
