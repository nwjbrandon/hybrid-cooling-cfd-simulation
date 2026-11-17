"""Run a validation case and compare it with its measurements (part 10).

Usage, in the container: `python -m simulation.validation CASE [--mesh medium]
[--turbulence rng|realizable] [--run RUN_ID]`. Each case lives in
`validation/<case>/`: a room file, the measured data as CSV and a README with
its source. The run is an ordinary run with its own replay; the comparison
samples its final volume along the measured lines (trilinear interpolation
between cell centres) and writes `validation/results/<case>-<mesh>-<model>.json`
and a plot.

Only cases with measured data in the repository are listed in `CASES`. V3 to V5,
V7 and V12 publish their data in figures only; they join when digitised.
"""

import argparse
import csv
import json
import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
from numpy.typing import NDArray

from simulation.case.volume_file import Volume, read_volume
from simulation.rooms import load_room

VALIDATION_DIR = Path(__file__).resolve().parent.parent / "validation"
RESULTS_DIR = VALIDATION_DIR / "results"


@dataclass(frozen=True)
class Line:
    """A measured line: how a CSV position maps to a point, and which quantity."""

    name: str
    point: Callable[[float], tuple[float, float, float]]
    quantity: Callable[[NDArray], float]
    """From (T, Ux, Uy, Uz) at the point to the measured quantity."""
    axis_label: str


@dataclass(frozen=True)
class Case:
    """A validation case: its folder, lines and acceptance."""

    folder: str
    lines: list[Line]
    acceptance_rms: float
    """Largest RMS error (in the measured quantity's units) accepted on any line."""
    reference: str


U0 = 0.455  # Annex 20 inlet velocity [Nielsen90]
H = 3.0
H_SLOT = 0.168

CASES: dict[str, Case] = {
    "v2_annex20": Case(
        folder="v2_annex20",
        lines=[
            Line(
                "x=H",
                lambda p: (H, 1.5, H - p * H),
                lambda s: s[1] / U0,
                "y/H from ceiling",
            ),
            Line(
                "x=2H",
                lambda p: (2 * H, 1.5, H - p * H),
                lambda s: s[1] / U0,
                "y/H from ceiling",
            ),
            Line(
                "y=h/2",
                lambda p: (p * H, 1.5, H - H_SLOT / 2),
                lambda s: s[1] / U0,
                "x/H",
            ),
            Line(
                "y=H-h/2",
                lambda p: (p * H, 1.5, H_SLOT / 2),
                lambda s: s[1] / U0,
                "x/H",
            ),
        ],
        # Part 10 asks for errors no worse than published RANS results; those aren't
        # tabulated in our sources, so 0.1 u0 RMS on every line is our working bar
        # until it is checked against the figures in [Zhang07] (progress.md).
        acceptance_rms=0.1,
        reference="Nielsen (1990), IEA Annex 20 2D test case",
    ),
}


def sample(volume: Volume, points: NDArray[np.float64]) -> NDArray[np.float64]:
    """Return (T, Ux, Uy, Uz) at each point, trilinear; NaN in solids."""
    centres = [(line[1:] + line[:-1]) / 2 for line in (volume.x, volume.y, volume.z)]
    nx, ny, _ = volume.shape
    fields = np.column_stack([volume.temperature_c, volume.velocity])
    out = np.full((len(points), 4), np.nan)
    for row, point in enumerate(points):
        corners = []
        for axis in range(3):
            c = centres[axis]
            v = float(np.clip(point[axis], c[0], c[-1]))
            hi = int(np.clip(np.searchsorted(c, v), 1, len(c) - 1))
            lo = hi - 1
            t = (v - c[lo]) / (c[hi] - c[lo]) if c[hi] > c[lo] else 0.0
            corners.append(((lo, 1 - t), (hi, t)))
        total = np.zeros(4)
        weight = 0.0
        for i, wi in corners[0]:
            for j, wj in corners[1]:
                for k, wk in corners[2]:
                    w = wi * wj * wk
                    value = fields[i + nx * (j + ny * k)]
                    if w > 0 and np.isfinite(value[0]):
                        total += w * value
                        weight += w
        if weight > 0.25:
            out[row] = total / weight
    return out


def read_measurements(case: Case) -> dict[str, NDArray[np.float64]]:
    """Return each line's (position, value) rows."""
    rows: dict[str, list[tuple[float, float]]] = {}
    with (VALIDATION_DIR / case.folder / "measurements.csv").open() as file:
        for row in csv.DictReader(file):
            rows.setdefault(row["line"], []).append(
                (float(row["position"]), float(row["u_mean_over_u0"]))
            )
    return {line: np.asarray(values) for line, values in rows.items()}


def compare(case: Case, volume: Volume) -> dict:
    """Return the error on each line, and whether the case passes."""
    measured = read_measurements(case)
    lines = {}
    for line in case.lines:
        data = measured[line.name]
        points = np.array([line.point(p) for p in data[:, 0]])
        computed = np.array([line.quantity(s) for s in sample(volume, points)])
        ok = np.isfinite(computed)
        error = computed[ok] - data[ok, 1]
        lines[line.name] = {
            "positions": data[:, 0].tolist(),
            "measured": data[:, 1].tolist(),
            "computed": [
                None if not math.isfinite(v) else round(float(v), 4) for v in computed
            ],
            "rms_error": round(float(np.sqrt(np.mean(error**2))), 4),
            "mean_error": round(float(np.mean(error)), 4),
            "max_abs_error": round(float(np.max(np.abs(error))), 4),
        }
    worst = max(v["rms_error"] for v in lines.values())
    return {
        "lines": lines,
        "worst_rms_error": worst,
        "acceptance_rms": case.acceptance_rms,
        "passed": worst <= case.acceptance_rms,
        "reference": case.reference,
    }


def plot(case: Case, result: dict, title: str, path: Path) -> None:
    """Draw measured against computed on every line."""
    figure, axes = plt.subplots(
        1, len(case.lines), figsize=(4 * len(case.lines), 4), dpi=110
    )
    for axis, line in zip(np.atleast_1d(axes), case.lines, strict=True):
        data = result["lines"][line.name]
        computed = [np.nan if v is None else v for v in data["computed"]]
        axis.plot(data["positions"], data["measured"], "o", ms=3, label="measured")
        axis.plot(data["positions"], computed, "-", label="CFD")
        axis.set_title(f"{line.name}  (RMS {data['rms_error']:.3f})", fontsize=9)
        axis.set_xlabel(line.axis_label)
        axis.set_ylabel("u / u0")
        axis.grid(alpha=0.3)
    np.atleast_1d(axes)[0].legend(fontsize=8)
    figure.suptitle(title, fontsize=10)
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)


def main() -> None:
    """Run (or reuse) a case's run, compare it, and write the results."""
    from simulation.case.run_simulation import run_simulation
    from simulation.runs import RunRequest, create_run, read_status, run_folder

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=sorted(CASES))
    parser.add_argument(
        "--mesh", choices=["coarse", "medium", "fine"], default="medium"
    )
    parser.add_argument("--turbulence", choices=["rng", "realizable"], default="rng")
    parser.add_argument("--run", help="Compare an existing run instead of running")
    parser.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    case = CASES[args.case]
    if args.run:
        folder = run_folder(args.run)
    else:
        room = load_room(VALIDATION_DIR / case.folder / "room.yaml")
        request = RunRequest(
            room=room,
            scenario=room.default_scenario(),
            mesh=args.mesh,
            turbulence=args.turbulence,
            scenario_name=f"validation {args.case}",
        )
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        print(f"Run {status.id}: {args.case}, {args.mesh}, {args.turbulence}")
        run_simulation(folder, args.cores)
        if read_status(folder).state != "succeeded":
            raise SystemExit(f"run failed:\n{read_status(folder).error}")
    result = compare(case, read_volume(folder / "volume.bin.gz"))
    summary = json.loads((folder / "summary.json").read_text())
    result |= {
        "run": folder.name,
        "mesh": summary["mesh"],
        "turbulence": summary.get("turbulence", args.turbulence),
        "cells": summary["cells"],
        "convergence": summary.get("convergence"),
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{args.case}-{result['mesh']}-{result['turbulence']}"
    (RESULTS_DIR / f"{stem}.json").write_text(json.dumps(result, indent=2))
    plot(
        case,
        result,
        f"{case.reference}: {result['mesh']}, {result['turbulence']}",
        RESULTS_DIR / f"{stem}.png",
    )
    print(json.dumps({k: result[k] for k in ("worst_rms_error", "passed", "cells")}))
    for name, line in result["lines"].items():
        print(f"{name}: RMS {line['rms_error']}, mean {line['mean_error']}")


if __name__ == "__main__":
    main()
