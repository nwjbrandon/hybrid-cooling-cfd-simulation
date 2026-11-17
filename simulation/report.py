"""A one-page report for a run, laid out like the consultant's (part 09, C52, C53).

`GET /api/runs/<id>/report` returns it as printable HTML (print to PDF from the
browser): the question and the answer, the inputs and their stated basis, the
method (solver, turbulence model, mesh, convergence, validation), maps at
0.6, 1.2 and 1.8 m and the section, the local discomfort metrics and the
traffic-light checks. Maps are drawn with matplotlib from the run's slices, so
the report needs nothing but the run folder.
"""

import base64
import gzip
import html
import io
import json
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from simulation.checks import RANK, Check, overall, run_checks
from simulation.constants import TARGET_ROOM_C
from simulation.runs import read_request, read_status, read_summary
from simulation.sweep import passes

VALIDATION_RESULTS = Path(__file__).resolve().parent.parent / "validation/results"
MAPS = (
    ("temp", "Air temperature", "°C", "RdYlBu_r", (15, 30)),
    ("speed", "Air speed", "m/s", "Blues", (0, 1.5)),
    ("pmv_adjusted", "PMV, ASHRAE 55", "", "RdBu_r", (-3, 3)),
)
LIGHT = {"green": "#15803d", "amber": "#b45309", "red": "#b91c1c"}


def build_report(folder: Path) -> str:
    """Return the run's report as a standalone HTML page."""
    request = read_request(folder)
    status = read_status(folder)
    summary = read_summary(folder)
    if summary is None:
        raise ValueError("This run has no results yet")
    room = request.room
    checks = (
        [Check(**c) for c in summary["checks"]]
        if summary.get("checks")
        else (run_checks(summary))
    )
    slices = json.loads(gzip.decompress((folder / "slices.json.gz").read_bytes()))
    sections = [
        _section("1. Question and answer", _decision(summary, checks)),
        _section("2. Inputs", _inputs(request, folder)),
        _section("3. Method", _method(summary)),
        _section("4. Results", _results(summary, slices, room)),
        _section("5. Checks", _checks_table(checks)),
        _section("6. Conclusion", _conclusion(summary, checks)),
    ]
    title = f"{room.name}: {request.scenario_name or 'default scenario'}"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(room.name)} report</title>
<style>
  body {{ font: 14px/1.45 system-ui, sans-serif; color: #1b1f24; background: #fff;
         max-width: 1000px; margin: 24px auto; padding: 0 16px; }}
  h1 {{ font-size: 22px; margin-bottom: 4px; }} h2 {{ font-size: 17px; margin-top: 28px;
       border-bottom: 1px solid #d0d7de; padding-bottom: 4px; }}
  table {{ border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 13px; }}
  td, th {{ text-align: left; padding: 3px 6px; border-top: 1px solid #e5e7eb;
           vertical-align: top; }}
  th {{ color: #57606a; font-weight: 600; }}
  .muted {{ color: #57606a; }} img {{ max-width: 100%; }}
  .light {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%;
            margin-right: 6px; }}
  .answer {{ font-size: 16px; padding: 8px 12px; border-left: 4px solid; }}
  section {{ break-inside: avoid-page; }}
  @media print {{ body {{ margin: 0; }} }}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p class="muted">Run {html.escape(status.id)}, {html.escape(request.mesh)} mesh,
finished {html.escape(_finished(status))}. Generated from the run's own files.</p>
{"".join(sections)}
</body></html>"""


def _section(title: str, body: str) -> str:
    return f"<section><h2>{html.escape(title)}</h2>{body}</section>"


def _finished(status) -> str:
    done = [s.finished_at for s in status.stages if s.finished_at]
    return done[-1].replace("T", " ")[:16] + " UTC" if done else "-"


def _decision(summary: dict, checks: list[Check]) -> str:
    occupied = summary["occupied"]
    mean = occupied["air_c"]["mean"]
    colour = overall(checks)
    below = mean <= TARGET_ROOM_C
    spare = (summary.get("estimate") or {}).get("spare_w")
    answer = (
        f"Does the room stay below {TARGET_ROOM_C:g} °C and comfortable? "
        f"<b>{'Yes' if below and colour != 'red' else 'No'}</b>: occupied zone mean "
        f"{mean:.1f} °C, mean ASHRAE PMV {occupied['pmv_adjusted']['mean']:+.2f}."
    )
    if spare is not None:
        answer += (
            f" Could the supply be reduced? The instant estimate shows "
            f"{spare / 1000:+.1f} kW spare cooling at {TARGET_ROOM_C:g} °C"
            + (
                "; run the minimum-supply finder to size it with CFD."
                if spare > 0 and passes(summary)
                else "."
            )
        )
    return f'<p class="answer" style="border-color:{LIGHT[colour]}">{answer}</p>'


def _inputs(request, folder: Path) -> str:
    room, scenario = request.room, request.scenario
    rows = [
        ("Room", f"{room.name}, {_area(room.footprint):.0f} m² x {room.height_m:g} m"),
        (
            "Supply",
            f"{scenario.supply_flow_m3_h:g} m³/h at {scenario.supply_c:g} °C "
            f"through {len(room.supplies)} diffuser(s)"
            + (
                f" (solved for a {scenario.target_room_c:g} °C room)"
                if scenario.target_room_c
                else ""
            ),
        ),
        ("Fans", f"{scenario.fans_on} of {len(room.fans)} running"),
        (
            "Loads",
            f"{scenario.people:g} people x {scenario.watts_per_person:g} W, "
            f"lights {scenario.lights_w:g} W, equipment {scenario.equipment_w:g} W",
        ),
        ("Outdoors", f"{scenario.outdoor_c:g} °C"),
        (
            "Occupants",
            f"{scenario.met:g} met, {scenario.clo:g} clo, {scenario.rh_pct:g} % RH",
        ),
    ]
    rows += [
        ("Device", f"{s.name}: {s.kind}, {s.flow_m3_h:g} m³/h") for s in room.supplies
    ]
    rows += [
        ("Fan", f"{f.name}: {f.kind}, {f.diameter_m:g} m, {f.flow_m3_h:g} m³/h")
        for f in room.fans
    ]
    rows += [
        (
            "Opening",
            f"{o.name}: {o.kind}, {o.state}, {o.width_m():g} x {o.height_m():g} m",
        )
        for o in room.openings
    ]
    table = _table(["", ""], rows, header=False)
    notes = _assumptions(room.id, folder)
    if notes:
        table += "<p><b>Assumptions and their basis</b> (from the room file):</p><ul>"
        table += "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>"
    return table


def _assumptions(room_id: str, folder: Path) -> list[str]:
    """Return the comments in the room file as written: they state the basis."""
    from simulation.rooms import ROOMS_DIR

    for path in (folder / "source.yaml", ROOMS_DIR / f"{room_id}.yaml"):
        if path.exists():
            notes = []
            for line in path.read_text().splitlines():
                if "#" in line and "yaml-language-server" not in line:
                    note = line.split("#", 1)[1].strip()
                    if note:
                        notes.append(note)
            return notes
    return []


def _method(summary: dict) -> str:
    convergence = summary.get("convergence") or {}
    rows = [
        (
            "Solver",
            "OpenFOAM v2512 buoyantBoussinesqSimpleFoam, steady RANS, "
            f"{_model(summary.get('turbulence'))} with buoyancy production",
        ),
        (
            "Mesh",
            f"{summary.get('mesh')} graded grid, {summary['cells']:,} air cells, "
            f"{summary.get('cell_size_min_m', '?')} to {summary.get('cell_size_m')} m",
        ),
        ("Convergence", _convergence(summary, convergence)),
        (
            "Energy balance",
            f"{summary['energy']['error_pct']:+.1f} % (heat removed "
            f"{summary['energy']['removed_w']} W against "
            f"{summary['energy']['added_w']} W put in)",
        ),
        (
            "Comfort",
            "PMV by ISO 7730 and by ASHRAE 55-2023 (elevated air speed); "
            "mean radiant temperature per point from the room's surfaces",
        ),
        (
            "Grid convergence",
            "not run for this room: `python -m simulation.case.grid_study ROOM` "
            "gives the GCI",
        ),
        ("Validation", _validation()),
    ]
    yplus = summary.get("yplus")
    if yplus:
        rows.insert(3, ("Wall y+", f"{yplus['p5']:.0f} to {yplus['p95']:.0f}"))
    return _table(["", ""], rows, header=False)


def _model(name: str | None) -> str:
    return {"realizable": "realizable k-ε"}.get(name or "", "RNG k-ε")


def _convergence(summary: dict, convergence: dict) -> str:
    if convergence.get("averaged"):
        return (
            f"oscillating without drift: fields averaged over iterations "
            f"{convergence.get('average_from')}-{summary.get('iterations')} "
            f"(±{convergence.get('oscillation_k', 0):.2f} K at the worst monitor)"
        )
    if summary.get("settled"):
        return f"converged after {summary.get('iterations')} iterations"
    return f"not converged after {summary.get('iterations')} iterations"


def _validation() -> str:
    path = VALIDATION_RESULTS / "v2_annex20-fine-rng.json"
    if not path.exists():
        return "see how-it-works.md"
    result = json.loads(path.read_text())
    return (
        f"IEA Annex 20 wall jet (V2), fine mesh, RNG: worst-line RMS "
        f"{result['worst_rms_error']:.3f} u0 against a working bar of "
        f"{result['acceptance_rms']:g} (validation/results)"
    )


def _results(summary: dict, slices: dict, room) -> str:
    occupied = summary["occupied"]
    rows = [
        (
            name,
            f"{occupied[key]['min']:.2f}",
            f"{occupied[key]['mean']:.2f}",
            f"{occupied[key]['max']:.2f}",
        )
        for name, key in (
            ("Air °C", "air_c"),
            ("Speed m/s", "speed_m_s"),
            ("PMV ASHRAE", "pmv_adjusted"),
            ("PMV ISO", "pmv"),
        )
    ]
    body = "<p>Occupied zone, 0.1 to 1.8 m:</p>" + _table(
        ["", "min", "mean", "max"], rows
    )
    body += f'<img alt="Maps" src="data:image/png;base64,{_maps(slices, room)}">'
    metrics = summary.get("metrics") or {}
    extra = []
    if metrics.get("draught", {}).get("scored"):
        extra.append(
            (
                "Draught rate, category B (< 20 %)",
                f"{metrics['draught']['pct_b']:.0f} % of cells",
            )
        )
    if metrics.get("head_ankle", {}).get("max_k") is not None:
        extra.append(
            ("Head-ankle difference, max", f"{metrics['head_ankle']['max_k']:.1f} K")
        )
    if metrics.get("mrt_c"):
        extra.append(
            (
                "Mean radiant temperature",
                f"{metrics['mrt_c']['min']:.1f}-{metrics['mrt_c']['max']:.1f} °C",
            )
        )
    if metrics.get("set_c"):
        extra.append(("SET, mean", f"{metrics['set_c']['mean']:.1f} °C"))
    quality = summary.get("air_quality") or {}
    if quality.get("co2_ppm"):
        extra.append(
            (
                "CO₂, occupied mean (max)",
                f"{quality['co2_ppm']['mean']:.0f} "
                f"({quality['co2_ppm']['max']:.0f}) ppm",
            )
        )
    for opening in summary.get("openings", []):
        extra.append(
            (
                opening["name"],
                f"{opening['exchange_m3_s'] * 3600:.0f} m³/h each way, "
                f"{-opening['heat_w'] / 1000:+.1f} kW into the room",
            )
        )
    if extra:
        body += _table(["", ""], extra, header=False)
    return body


def _maps(slices: dict, room) -> str:
    """Return a PNG (base64) with each map at each height and in the section."""
    grid = slices["grid"]
    if "x" in grid:
        x, y, z = (np.asarray(grid[a]) for a in ("x", "y", "z"))
    else:  # uniform grids before run format 4
        x, y, z = (
            grid["origin"][a] + grid["spacing"][a] * np.arange(grid["counts"][a] + 1)
            for a in range(3)
        )
    layers = [(f"{key} m", slices["plan"][key], x, y) for key in sorted(slices["plan"])]
    if slices.get("section"):
        layers.append(
            (
                f"section at y = {slices['section']['y']:.1f} m",
                slices["section"]["fields"],
                x,
                z,
            )
        )
    figure, axes = plt.subplots(
        len(MAPS), len(layers), figsize=(3.4 * len(layers), 2.9 * len(MAPS)), dpi=100
    )
    axes = np.atleast_2d(axes)
    for row, (field, label, unit, cmap, limits) in enumerate(MAPS):
        for column, (where, fields, across, up) in enumerate(layers):
            axis = axes[row, column]
            values = np.array(
                [np.nan if v is None else v for v in fields.get(field, [])], dtype=float
            )
            if values.size == (len(across) - 1) * (len(up) - 1):
                image = axis.pcolormesh(
                    across,
                    up,
                    values.reshape(len(up) - 1, len(across) - 1),
                    cmap=cmap,
                    vmin=limits[0],
                    vmax=limits[1],
                )
                figure.colorbar(image, ax=axis, shrink=0.8, label=unit)
            axis.set_aspect("equal")
            axis.set_title(f"{label}, {where}", fontsize=9)
            axis.tick_params(labelsize=7)
    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png")
    plt.close(figure)
    return base64.b64encode(buffer.getvalue()).decode()


def _checks_table(checks: list[Check]) -> str:
    rows = sorted(checks, key=lambda c: -RANK[c.status])
    return _table(
        ["", "Check", "Why"],
        [
            (
                f'<span class="light" style="background:{LIGHT[c.status]}"></span>'
                f"{c.status}",
                f"{c.kind}: {html.escape(c.name)}",
                html.escape(c.reason),
            )
            for c in rows
        ],
        escape=False,
    )


def _conclusion(summary: dict, checks: list[Check]) -> str:
    reds = [c for c in checks if c.status == "red"]
    ambers = [c for c in checks if c.status == "amber"]
    if not reds and not ambers:
        text = "Every check is green."
    elif not reds:
        text = f"No check fails; {len(ambers)} need a look: " + "; ".join(
            f"{c.name} ({c.reason})" for c in ambers
        )
    else:
        text = f"{len(reds)} check(s) fail: " + "; ".join(
            f"{c.name} ({c.reason})" for c in reds
        )
    text = text.rstrip(".") + "."
    text += (
        " The results show how the design behaves under the stated assumptions; the "
        "model hasn't been calibrated against sensors in this room."
    )
    return f"<p>{html.escape(text)}</p>"


def _table(head: list[str], rows: list[tuple], header: bool = True, escape=True) -> str:
    cell = html.escape if escape else str
    top = (
        "<tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in head) + "</tr>"
        if header
        else ""
    )
    body = "".join(
        "<tr>" + "".join(f"<td>{cell(str(v))}</td>" for v in row) + "</tr>"
        for row in rows
    )
    return f"<table>{top}{body}</table>"


def _area(points) -> float:
    total = 0.0
    for i, (x0, y0) in enumerate(points):
        x1, y1 = points[(i + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2
