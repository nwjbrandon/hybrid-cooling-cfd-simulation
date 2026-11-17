"""Save what the flow looks like every few hundred iterations while it solves.

OpenFOAM's `probes` function object writes the temperature and velocity at every
cell in the viewer's slices (see `layer_cells`). Each poll reads the rows written
since the last one and saves each as `snapshots/<iteration>.json.gz`. Snapshots
hold temperature and air speed only: comfort is scored once, on the final
result, because it needs the final mean radiant temperature.
"""

import gzip
import json
import re
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from simulation.case.slice_layers import SECTION, layer_cells, slice_layers, to_grid
from simulation.case.steady_state import (
    ENERGY_TOLERANCE_PCT,
    KELVIN,
    MASS_TOLERANCE_PCT,
    MONITOR_BAND_K,
    WINDOW_ITERATIONS,
    Monitors,
    energy_error_pct,
)
from simulation.case.volume_file import Volume, write_volume
from simulation.case.write_case import CasePlan

SNAPSHOTS_DIR = "snapshots"
INDEX_FILE = "index.json"
VOLUMES_FILE = "volumes.json"
"""Iterations that also have a volume file (format 5 and later)."""
FINAL_VOLUME_FILE = "volume.bin.gz"
HISTORY_FILE = "history.json"
MAX_HISTORY_POINTS = 1000

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_VECTOR = re.compile(rf"\(({_NUMBER}) ({_NUMBER}) ({_NUMBER})\)")


class ProbeReader:
    """Read new rows of the probe files on each call, from where the last left off."""

    def __init__(self, case_dir: Path, name: str = "slices") -> None:
        """Read the probe files of the `name` function object in `case_dir`."""
        self.root = case_dir / f"postProcessing/{name}"
        # A restarted solver writes into a folder named by its start iteration.
        self._offsets: dict[Path, int] = {}
        self._partial: dict[Path, str] = {}
        self._temperature: dict[int, NDArray[np.float64]] = {}
        self._velocity: dict[int, NDArray[np.float64]] = {}

    def read(self) -> list[tuple[int, NDArray[np.float64], NDArray[np.float64]]]:
        """Return (iteration, temperature in K, velocity) for each complete new row."""
        for line in self._new_lines("T"):
            iteration, _, values = line.partition(" ")
            self._temperature[int(float(iteration))] = np.array(
                values.split(), dtype=float
            )
        for line in self._new_lines("U"):
            iteration, _, values = line.partition(" ")
            self._velocity[int(float(iteration))] = np.array(
                _VECTOR.findall(values), dtype=float
            ).reshape(-1, 3)
        ready = sorted(set(self._temperature) & set(self._velocity))
        return [(i, self._temperature.pop(i), self._velocity.pop(i)) for i in ready]

    def _new_lines(self, field: str) -> list[str]:
        lines: list[str] = []
        for path in time_folder_files(self.root, field):
            with path.open("r") as file:
                file.seek(self._offsets.get(path, 0))
                text = self._partial.get(path, "") + file.read()
                self._offsets[path] = file.tell()
            *complete, self._partial[path] = text.split("\n")
            lines += [
                " ".join(line.split())
                for line in complete
                if line.strip() and not line.lstrip().startswith("#")
            ]
        return lines


def time_folder_files(root: Path, name: str) -> list[Path]:
    """Return `root/<start>/name` for every start iteration, in order."""
    if not root.exists():
        return []
    folders = [f for f in root.iterdir() if f.is_dir() and _is_number(f.name)]
    return [
        f / name
        for f in sorted(folders, key=lambda f: float(f.name))
        if (f / name).exists()
    ]


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


class VolumeWriter:
    """Turn volume probe rows into `snapshots/<iteration>.vol.bin.gz` files."""

    def __init__(self, plan: CasePlan, run_dir: Path) -> None:
        """Prepare to write the plan's sampled air cells."""
        self.folder = run_dir / SNAPSHOTS_DIR
        self.folder.mkdir(exist_ok=True)
        self.sampling = plan.volume_sampling
        self.iterations: list[int] = []

    def write(
        self,
        iteration: int,
        temperature_k: NDArray[np.float64],
        velocity: NDArray[np.float64],
    ) -> None:
        """Save one volume and list it in `volumes.json`."""
        count = len(self.sampling.labels)
        if len(temperature_k) != count or len(velocity) != count:
            return
        write_volume(
            self.folder / f"{iteration}.vol.bin.gz",
            Volume(
                x=self.sampling.x,
                y=self.sampling.y,
                z=self.sampling.z,
                temperature_c=self.sampling.dense(temperature_k - KELVIN),
                velocity=self.sampling.dense(velocity),
                iteration=iteration,
                stride=self.sampling.stride,
            ),
        )
        self.iterations.append(iteration)
        (self.folder / VOLUMES_FILE).write_text(json.dumps(sorted(self.iterations)))


class SnapshotWriter:
    """Turn probe rows into snapshot files for the viewer."""

    def __init__(self, plan: CasePlan, run_dir: Path) -> None:
        """Map the probes, in label order, onto the viewer's layers."""
        self.folder = run_dir / SNAPSHOTS_DIR
        self.folder.mkdir(exist_ok=True)
        cells = layer_cells(plan.grid, plan.room, plan.selection.fluid)
        index = plan.grid.indices(plan.grid.centres()[cells])
        self.layers = [
            (layer, *layer.pick(index)) for layer in slice_layers(plan.grid, plan.room)
        ]
        self.probes = len(cells)
        self.iterations: list[int] = []

    def write(
        self,
        iteration: int,
        temperature_k: NDArray[np.float64],
        velocity: NDArray[np.float64],
    ) -> None:
        """Save one snapshot and add it to the index."""
        if len(temperature_k) != self.probes or len(velocity) != self.probes:
            return
        air_c = temperature_k - KELVIN
        speed = np.linalg.norm(velocity, axis=1)
        snapshot: dict = {"iteration": iteration, "plan": {}, "section": None}
        for layer, mask, flat in self.layers:
            values = {
                "temp": to_grid(flat, air_c[mask], layer.size, 2),
                "speed": to_grid(flat, speed[mask], layer.size, 2),
                "ux": to_grid(flat, velocity[mask, 0], layer.size, 2),
            }
            if layer.key == SECTION:
                values["uz"] = to_grid(flat, velocity[mask, 2], layer.size, 2)
                snapshot["section"] = {"y": layer.position, "fields": values}
            else:
                values["uy"] = to_grid(flat, velocity[mask, 1], layer.size, 2)
                snapshot["plan"][layer.key] = values
        with gzip.open(self.folder / f"{iteration}.json.gz", "wt") as file:
            json.dump(snapshot, file, separators=(",", ":"))
        self.iterations.append(iteration)
        (self.folder / INDEX_FILE).write_text(json.dumps(sorted(self.iterations)))


def write_history(
    plan: CasePlan,
    run_dir: Path,
    history: NDArray[np.float64],
    monitors: Monitors | None = None,
    average_from: int | None = None,
    envelope_rows: NDArray[np.float64] | None = None,
) -> None:
    """Write the outlet temperature, energy balance and monitors for the chart."""
    if not len(history):
        return
    step = max(1, len(history) // MAX_HISTORY_POINTS)
    rows = history[::step]
    fixed = plan.selection.fixed_heat_w()
    outlet_c = rows[:, 1] - KELVIN
    if envelope_rows is not None and len(envelope_rows):
        envelope = np.interp(rows[:, 0], envelope_rows[:, 0], envelope_rows[:, 1])
    else:
        envelope = np.full(len(rows), _estimated_envelope_w(plan))
    added_series = fixed + envelope
    payload = {
        "iterations": rows[:, 0].astype(int).tolist(),
        "outlet_c": np.round(outlet_c, 3).tolist(),
        "energy_error_pct": [
            round(energy_error_pct(t, plan.loads.supplies, a), 2)
            for t, a in zip(outlet_c.tolist(), added_series.tolist(), strict=True)
        ],
        "estimate_c": round(plan.zone.room_c, 2),
        "band_k": MONITOR_BAND_K,
        "window": WINDOW_ITERATIONS,
        "energy_tolerance_pct": ENERGY_TOLERANCE_PCT,
        "mass_tolerance_pct": MASS_TOLERANCE_PCT,
        "max_iterations": plan.max_iterations,
        "average_from": average_from,
    }
    if monitors is not None and len(monitors.iterations):
        step_m = max(1, len(monitors.iterations) // MAX_HISTORY_POINTS)
        payload["monitors"] = {
            "iterations": monitors.iterations[::step_m].astype(int).tolist(),
            "temp_c": np.round(monitors.temperature_k[::step_m] - KELVIN, 3).T.tolist(),
            "speed_m_s": np.round(monitors.speed_m_s[::step_m], 3).T.tolist(),
            "points": [list(p) for p in plan.monitor_points_cached],
        }
    (run_dir / HISTORY_FILE).write_text(json.dumps(payload))


def _estimated_envelope_w(plan: CasePlan) -> float:
    """Return the envelope gain at the estimate's room temperature."""
    return sum(
        z.ua_w_k * (z.outdoor_c - plan.zone.room_c) for z in plan.selection.envelope
    )
