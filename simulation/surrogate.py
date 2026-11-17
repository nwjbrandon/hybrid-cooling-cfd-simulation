"""A fast stand-in for CFD from a room's past runs: POD first (part 09, C55).

From finished runs of one room on one mesh (the same mesh signature), with
scenario inputs that differ between them (a sweep): the temperature fields
are stacked, their mean taken out, and the main patterns (proper orthogonal
decomposition, the SVD of the stack) kept until 99.9 % of the variance is
explained. Each run is then a few pattern weights, which radial basis functions
interpolate over the inputs (scaled to their sweep range). A prediction is the
mean plus the interpolated weights times the patterns: milliseconds, not
minutes.

Its error is measured by leaving each run out in turn and predicting it from
the rest. It is a preview: outside the inputs' range it isn't trusted, and a
run confirms it (part 09). The 3D neural operator (C74) waits for a few hundred
runs of a room and the open BEAR-CFD benchmark.

    python -m simulation.surrogate build meeting-room --mesh coarse
    python -m simulation.surrogate predict meeting-room --mesh coarse --set supply_c=17
"""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.interpolate import RBFInterpolator

from simulation.case.volume_file import Volume, read_volume
from simulation.constants import OCCUPIED_ZONE_M
from simulation.runs import list_runs, read_request, read_summary, runs_dir_or_default

ENERGY = 0.999
VOLUME_FILE = "volume.bin.gz"
NUMERIC_INPUTS = (
    "supply_flow_m3_h",
    "supply_c",
    "fans_on",
    "fan_flow_m3_h",
    "people",
    "lights_w",
    "equipment_w",
    "outdoor_c",
)


@dataclass
class Surrogate:
    """POD patterns of a room's temperature and their weights over the inputs."""

    room_id: str
    mesh: str
    inputs: list[str]
    low: np.ndarray
    high: np.ndarray
    points: np.ndarray
    """The runs' inputs, scaled to 0-1."""
    weights: np.ndarray
    mean: np.ndarray
    modes: np.ndarray
    air: np.ndarray
    """Which cells of the dense grid are air."""
    grid: tuple[np.ndarray, np.ndarray, np.ndarray]
    energy: float
    held_out_k: float | None = None
    """Median occupied-mean error predicting each run from the others, K."""

    def predict(self, values: dict[str, float]) -> np.ndarray:
        """Return the temperature of every air cell, °C."""
        x = self._scale(values)
        interpolator = RBFInterpolator(
            self.points, self.weights, kernel="thin_plate_spline", degree=1
        )
        return self.mean + interpolator(x[None, :])[0] @ self.modes

    def in_range(self, values: dict[str, float]) -> bool:
        """Return whether the inputs are inside the runs' range."""
        x = self._scale(values)
        return bool(np.all((x >= -1e-9) & (x <= 1 + 1e-9)))

    def volume(self, values: dict[str, float]) -> Volume:
        """Return a prediction as a volume, like a run's."""
        dense = np.full(self.air.shape, np.nan)
        dense[self.air] = self.predict(values)
        x, y, z = self.grid
        return Volume(x, y, z, dense, np.zeros((len(dense), 3)))

    def save(self, path: Path) -> None:
        """Write the surrogate to a `.npz` file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path,
            meta=json.dumps(
                {
                    "room_id": self.room_id,
                    "mesh": self.mesh,
                    "inputs": self.inputs,
                    "energy": self.energy,
                    "held_out_k": self.held_out_k,
                }
            ),
            low=self.low,
            high=self.high,
            points=self.points,
            weights=self.weights,
            mean=self.mean,
            modes=self.modes,
            air=self.air,
            x=self.grid[0],
            y=self.grid[1],
            z=self.grid[2],
        )

    @classmethod
    def load(cls, path: Path) -> Surrogate:
        """Read a surrogate written by `save`."""
        data = np.load(path)
        meta = json.loads(str(data["meta"]))
        return cls(
            room_id=meta["room_id"],
            mesh=meta["mesh"],
            inputs=meta["inputs"],
            low=data["low"],
            high=data["high"],
            points=data["points"],
            weights=data["weights"],
            mean=data["mean"],
            modes=data["modes"],
            air=data["air"],
            grid=(data["x"], data["y"], data["z"]),
            energy=meta["energy"],
            held_out_k=meta.get("held_out_k"),
        )

    def _scale(self, values: dict[str, float]) -> np.ndarray:
        raw = np.array([values[name] for name in self.inputs], dtype=float)
        span = np.where(self.high > self.low, self.high - self.low, 1.0)
        return (raw - self.low) / span


def build(
    samples: list[tuple[dict[str, float], Volume]],
    inputs: list[str],
    room_id: str = "",
    mesh: str = "",
    energy: float = ENERGY,
) -> Surrogate:
    """Return the surrogate of a set of runs: (inputs, final volume) each.

    Raises:
        ValueError: Fewer runs than inputs plus two, or the runs' grids differ.
    """
    if len(samples) < len(inputs) + 2:
        raise ValueError(
            f"{len(samples)} runs for {len(inputs)} inputs: need at least "
            f"{len(inputs) + 2}"
        )
    first = samples[0][1]
    air = ~np.isnan(first.temperature_c)
    for _, volume in samples[1:]:
        if volume.temperature_c.shape != first.temperature_c.shape:
            raise ValueError("the runs are on different grids")
        air &= ~np.isnan(volume.temperature_c)
    stack = np.array([volume.temperature_c[air] for _, volume in samples])
    raw = np.array([[values[name] for name in inputs] for values, _ in samples])
    low, high = raw.min(axis=0), raw.max(axis=0)
    span = np.where(high > low, high - low, 1.0)
    mean = stack.mean(axis=0)
    _, singular, rows = np.linalg.svd(stack - mean, full_matrices=False)
    variance = singular**2
    total = variance.sum()
    kept = (
        int(np.searchsorted(np.cumsum(variance) / total, energy) + 1)
        if total > 0
        else 1
    )
    kept = min(kept, len(samples) - 1) or 1
    modes = rows[:kept]
    weights = (stack - mean) @ modes.T
    return Surrogate(
        room_id=room_id,
        mesh=mesh,
        inputs=list(inputs),
        low=low,
        high=high,
        points=(raw - low) / span,
        weights=weights,
        mean=mean,
        modes=modes,
        air=air,
        grid=(first.x, first.y, first.z),
        energy=float(variance[:kept].sum() / total) if total > 0 else 1.0,
    )


def leave_one_out(
    samples: list[tuple[dict[str, float], Volume]], inputs: list[str]
) -> list[dict]:
    """Predict each run from the others: its error over the air and occupied zone."""
    errors = []
    for k, (values, volume) in enumerate(samples):
        rest = samples[:k] + samples[k + 1 :]
        try:
            model = build(rest, inputs)
        except ValueError:
            continue
        truth = volume.temperature_c[model.air]
        predicted = model.predict(values)
        occupied = _occupied(model)
        errors.append(
            {
                "run": k,
                "inputs": values,
                "rms_k": round(float(np.sqrt(np.mean((predicted - truth) ** 2))), 3),
                "max_k": round(float(np.max(np.abs(predicted - truth))), 3),
                "occupied_mean_error_k": round(
                    float(np.mean(predicted[occupied]) - np.mean(truth[occupied])), 3
                ),
                "inside_range": model.in_range(values),
            }
        )
    return errors


def held_out(scores: list[dict]) -> float | None:
    """Return the median occupied-mean error over the left-out runs, K."""
    errors = [abs(s["occupied_mean_error_k"]) for s in scores]
    return round(float(np.median(errors)), 3) if errors else None


def preview(model: Surrogate, scenario) -> dict:
    """Return the surrogate's occupied mean for a scenario.

    Shown beside the instant estimate (part 09: a preview, confirmed with CFD).
    """
    values = {name: float(getattr(scenario, name)) for name in model.inputs}
    field = model.predict(values)
    return {
        "mesh": model.mesh,
        "runs": len(model.points),
        "inputs": model.inputs,
        "occupied_c": round(float(np.mean(field[_occupied(model)])), 2),
        "held_out_k": model.held_out_k,
        "inside_range": model.in_range(values),
    }


def _occupied(model: Surrogate) -> np.ndarray:
    x, y, z = model.grid
    nx, ny, _nz = len(x) - 1, len(y) - 1, len(z) - 1
    zc = (z[1:] + z[:-1]) / 2
    heights = np.repeat(zc, nx * ny)
    low, high = OCCUPIED_ZONE_M
    return ((heights >= low) & (heights <= high))[model.air]


def room_samples(
    room_id: str, mesh: str, runs_dir: Path | None = None
) -> tuple[list[tuple[dict[str, float], Volume]], list[str]]:
    """Return a room's finished runs on one mesh with their varying inputs."""
    folder = runs_dir_or_default(runs_dir)
    found, signatures = [], []
    for status in list_runs(folder):
        if status.state != "succeeded" or status.mesh != mesh:
            continue
        path = folder / status.id
        try:
            request = read_request(path)
        except OSError, ValueError:
            continue
        if request.room.id != room_id or not (path / VOLUME_FILE).exists():
            continue
        summary = read_summary(path) or {}
        signatures.append(summary.get("mesh_signature"))
        values = {
            name: float(getattr(request.scenario, name)) for name in NUMERIC_INPUTS
        }
        found.append((values, read_volume(path / VOLUME_FILE)))
    if found:
        # Keep the most common mesh: a room edited since has other runs too.
        common = max(set(signatures), key=signatures.count)
        found = [s for s, sig in zip(found, signatures, strict=True) if sig == common]
    varying = [
        name
        for name in NUMERIC_INPUTS
        if len({values[name] for values, _ in found}) > 1
    ]
    return found, varying


def surrogate_path(room_id: str, mesh: str, runs_dir: Path | None = None) -> Path:
    """Return where a room's surrogate is kept."""
    return runs_dir_or_default(runs_dir) / "surrogates" / f"{room_id}-{mesh}.npz"


def main(argv: list[str] | None = None) -> int:
    """Build a room's surrogate from its runs, or predict with it."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("build", help="Fit and score from the room's runs")
    make.add_argument("room")
    make.add_argument("--mesh", default="coarse")
    guess = commands.add_parser("predict", help="Occupied mean for some inputs")
    guess.add_argument("room")
    guess.add_argument("--mesh", default="coarse")
    guess.add_argument("--set", action="append", default=[], help="name=value")
    args = parser.parse_args(argv)
    path = surrogate_path(args.room, args.mesh)
    if args.command == "build":
        samples, inputs = room_samples(args.room, args.mesh)
        model = build(samples, inputs, args.room, args.mesh)
        scores = leave_one_out(samples, inputs)
        model.held_out_k = held_out(scores)
        model.save(path)
        print(
            json.dumps(
                {
                    "runs": len(samples),
                    "inputs": inputs,
                    "modes": len(model.modes),
                    "energy": round(model.energy, 5),
                    "leave_one_out": scores,
                    "saved": str(path),
                },
                indent=2,
            )
        )
        return 0
    model = Surrogate.load(path)
    values = dict(zip(model.inputs, model.low.tolist(), strict=True))
    for item in args.set:
        name, _, value = item.partition("=")
        values[name] = float(value)
    field = model.predict(values)
    occupied = _occupied(model)
    print(
        json.dumps(
            {
                "inputs": values,
                "occupied_mean_c": round(float(np.mean(field[occupied])), 2),
                "inside_range": model.in_range(values),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
