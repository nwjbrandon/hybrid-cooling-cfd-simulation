"""Turn a DXF floor plan into a room file for review (part 07, C41).

Hand-writing a big room is impractical, so a plan drawing gives the geometry
and a device list gives the devices. What is read, by layer (names are
matched without case; change them with `--layer KIND=NAME`):

| Layer | Entities | Becomes |
| --- | --- | --- |
| `ROOM` | one closed polyline | the footprint |
| `COLUMNS` | closed polylines, circles | full-height polygon obstacles |
| `OBSTACLES` | closed polylines, circles | polygon obstacles `--obstacle-height` tall |
| `VOIDS` | closed polylines | holes in a `--level` slab (with `--level Z`) |
| `DOORS` | lines on a wall | doors (`--door-height`), closed |
| `SUPPLIES` | block inserts, points, circles | ceiling diffusers |
| `RETURNS` | block inserts, points, circles | ceiling return grilles |

A supply's block name is taken as a library model when the library has it.
Block attributes `NAME` and `FLOW` (m³/h) name it and give its flow; a device
list CSV (`name,kind,x,y,z,model,flow_m3_h`, kind `supply` or `return`) adds
devices or overrides the drawing's by name. Units come from the drawing's
`$INSUNITS` (millimetres when not set, as most plans are), and the plan is moved
so its lowest corner is at (0, 0).

The result is a starting point to review: loads, people, external walls and
scenarios aren't in a plan, so it says what to add in its comments.

    python -m simulation.import_dxf plan.dxf --height 3 --id my-room \
        -o rooms/my-room.yaml
"""

import argparse
import csv
import math
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.document import Drawing
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from simulation.room import Room

LAYERS = {
    "room": "ROOM",
    "columns": "COLUMNS",
    "obstacles": "OBSTACLES",
    "voids": "VOIDS",
    "doors": "DOORS",
    "supplies": "SUPPLIES",
    "returns": "RETURNS",
}
UNIT_TO_M = {0: 0.001, 1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
"""$INSUNITS codes: unitless (taken as mm), inches, feet, mm, cm, m."""
CIRCLE_SIDES = 8
DIFFUSER_FACE_M = 0.6
DEFAULT_FLOW_M3_H = 300.0
WALL_TOLERANCE_M = 0.05


class DxfImportError(ValueError):
    """The drawing can't become a room: what is missing or wrong."""


@dataclass
class Device:
    """A diffuser or grille from the drawing or the device list."""

    name: str
    kind: str
    x: float
    y: float
    z: float | None = None
    model: str | None = None
    flow_m3_h: float | None = None


@dataclass
class Plan:
    """What the drawing holds, in metres from its lowest corner."""

    footprint: list[tuple[float, float]]
    columns: list[list[tuple[float, float]]] = field(default_factory=list)
    obstacles: list[list[tuple[float, float]]] = field(default_factory=list)
    voids: list[list[tuple[float, float]]] = field(default_factory=list)
    doors: list[tuple[tuple[float, float], tuple[float, float]]] = field(
        default_factory=list
    )
    devices: list[Device] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def read_plan(doc: Drawing, layers: dict[str, str] | None = None) -> Plan:
    """Return the plan's shapes and devices from a DXF drawing.

    Raises:
        DxfImportError: No closed outline on the room layer, or more than one.
    """
    names = {kind: name.upper() for kind, name in (LAYERS | (layers or {})).items()}
    scale = UNIT_TO_M.get(int(doc.header.get("$INSUNITS", 0)), 0.001)
    by_layer: dict[str, list] = {kind: [] for kind in names}
    skipped: list[str] = []
    kind_of = {name: kind for kind, name in names.items()}
    for entity in doc.modelspace():
        kind = kind_of.get(entity.dxf.layer.upper())
        if kind:
            by_layer[kind].append(entity)
    outlines = [s for e in by_layer["room"] if (s := _shape(e, scale, skipped))]
    if len(outlines) != 1:
        raise DxfImportError(
            f"the {names['room']} layer needs exactly one closed outline "
            f"(found {len(outlines)})"
        )
    footprint = outlines[0]
    x0 = min(p[0] for p in footprint)
    y0 = min(p[1] for p in footprint)

    def moved(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        return [(_r(x - x0), _r(y - y0)) for x, y in points]

    plan = Plan(footprint=moved(footprint), skipped=skipped)
    for kind in ("columns", "obstacles", "voids"):
        for entity in by_layer[kind]:
            shape = _shape(entity, scale, skipped)
            if shape:
                getattr(plan, kind).append(moved(shape))
    for entity in by_layer["doors"]:
        if entity.dxftype() == "LINE":
            a, b = moved(
                [
                    (entity.dxf.start.x * scale, entity.dxf.start.y * scale),
                    (entity.dxf.end.x * scale, entity.dxf.end.y * scale),
                ]
            )
            plan.doors.append((a, b))
        else:
            skipped.append(f"{entity.dxftype()} on {names['doors']} (a door is a line)")
    for kind in ("supplies", "returns"):
        count = 0
        for entity in by_layer[kind]:
            device = _device(entity, scale)
            if device is None:
                skipped.append(f"{entity.dxftype()} on {names[kind]}")
                continue
            count += 1
            device.kind = "supply" if kind == "supplies" else "return"
            device.x, device.y = _r(device.x - x0), _r(device.y - y0)
            device.name = device.name or f"{device.kind.title()} {count}"
            plan.devices.append(device)
    return plan


def _r(value: float) -> float:
    rounded = round(float(value), 3)
    return int(rounded) if float(rounded).is_integer() else rounded


def _shape(entity: Any, scale: float, skipped: list[str]) -> list | None:
    """Return a closed outline in metres, or None (and say why) for anything else."""
    kind = entity.dxftype()
    if kind == "LWPOLYLINE" and entity.closed:
        points = [(x * scale, y * scale) for x, y in entity.get_points("xy")]
    elif kind == "POLYLINE" and entity.is_closed:
        points = [
            (v.dxf.location.x * scale, v.dxf.location.y * scale)
            for v in entity.vertices
        ]
    elif kind == "CIRCLE":
        cx, cy, r = entity.dxf.center.x, entity.dxf.center.y, entity.dxf.radius
        points = [
            (
                (
                    cx
                    + r
                    * math.cos(math.pi / CIRCLE_SIDES + 2 * math.pi * k / CIRCLE_SIDES)
                )
                * scale,
                (
                    cy
                    + r
                    * math.sin(math.pi / CIRCLE_SIDES + 2 * math.pi * k / CIRCLE_SIDES)
                )
                * scale,
            )
            for k in range(CIRCLE_SIDES)
        ]
    else:
        skipped.append(f"{kind} on {entity.dxf.layer} (not a closed outline)")
        return None
    if len(points) > 2 and points[0] == points[-1]:
        points = points[:-1]
    return points if len(points) >= 3 else None


def _device(entity: Any, scale: float) -> Device | None:
    """Return a device at a block insert, point or circle (centre), else None."""
    kind = entity.dxftype()
    if kind == "INSERT":
        attributes = {a.dxf.tag.upper(): a.dxf.text for a in entity.attribs}
        flow = attributes.get("FLOW")
        return Device(
            name=attributes.get("NAME", ""),
            kind="",
            x=entity.dxf.insert.x * scale,
            y=entity.dxf.insert.y * scale,
            model=entity.dxf.name,
            flow_m3_h=float(flow) if flow else None,
        )
    if kind == "POINT":
        return Device(
            "", "", entity.dxf.location.x * scale, entity.dxf.location.y * scale
        )
    if kind == "CIRCLE":
        return Device("", "", entity.dxf.center.x * scale, entity.dxf.center.y * scale)
    return None


def read_device_list(text: str) -> list[Device]:
    """Return the devices in a device list CSV.

    Raises:
        DxfImportError: A row without a name, a kind, or a position.
    """
    devices = []
    for number, row in enumerate(csv.DictReader(StringIO(text)), start=2):
        try:
            devices.append(
                Device(
                    name=row["name"].strip(),
                    kind=row["kind"].strip().lower(),
                    x=float(row["x"]),
                    y=float(row["y"]),
                    z=float(row["z"]) if row.get("z") else None,
                    model=(row.get("model") or "").strip() or None,
                    flow_m3_h=float(row["flow_m3_h"]) if row.get("flow_m3_h") else None,
                )
            )
        except (KeyError, ValueError, AttributeError) as error:
            raise DxfImportError(f"device list line {number}: {error}") from error
        if devices[-1].kind not in ("supply", "return") or not devices[-1].name:
            raise DxfImportError(
                f"device list line {number}: needs a name and kind supply or return"
            )
    return devices


def build_room(
    plan: Plan,
    *,
    room_id: str,
    name: str,
    height_m: float,
    devices: list[Device] | None = None,
    obstacle_height_m: float = 1.1,
    door_height_m: float = 2.1,
    level_z_m: float | None = None,
) -> dict:
    """Return the room file's data: the plan's shapes and devices as a room.

    Devices from the list replace the drawing's of the same name and add the
    rest. A block name that is a library diffuser becomes the supply's `model`.
    """
    from simulation.library import library

    diffusers = library()["diffusers"]
    by_name = {d.name: d for d in plan.devices}
    for device in devices or []:
        by_name[device.name] = device
    supplies, returns = [], []
    for device in by_name.values():
        z = device.z if device.z is not None else height_m
        item: dict[str, Any] = {
            "name": device.name,
            "centre": [device.x, device.y, z],
            "size": [DIFFUSER_FACE_M, DIFFUSER_FACE_M, 0],
        }
        if device.kind == "supply":
            if device.model in diffusers:
                item["model"] = device.model
                face = diffusers[device.model].get("face_m")
                if face:
                    item["size"] = [face[0], face[1], 0]
            item["flow_m3_h"] = device.flow_m3_h or DEFAULT_FLOW_M3_H
            supplies.append(item)
        else:
            if device.flow_m3_h:
                item["flow_m3_h"] = device.flow_m3_h
            returns.append(item)
    if not supplies or not returns:
        raise DxfImportError(
            "the plan needs at least one supply and one return "
            "(on the SUPPLIES and RETURNS layers, or in the device list)"
        )
    obstacles = [
        {"name": f"Column {k}", "polygon": shape, "z_m": [0, height_m]}
        for k, shape in enumerate(plan.columns, start=1)
    ] + [
        {"name": f"Obstacle {k}", "polygon": shape, "z_m": [0, obstacle_height_m]}
        for k, shape in enumerate(plan.obstacles, start=1)
    ]
    openings = []
    for k, (a, b) in enumerate(plan.doors, start=1):
        width = math.hypot(b[0] - a[0], b[1] - a[1])
        along_x = abs(b[0] - a[0]) >= abs(b[1] - a[1])
        openings.append(
            {
                "name": f"Door {k}",
                "centre": [
                    _r((a[0] + b[0]) / 2),
                    _r((a[1] + b[1]) / 2),
                    _r(door_height_m / 2),
                ],
                "size": [_r(width), 0, door_height_m]
                if along_x
                else [0, _r(width), door_height_m],
                "kind": "door_hinged",
                "state": "closed",
            }
        )
    data: dict[str, Any] = {
        "id": room_id,
        "name": name,
        "description": "Imported from a DXF plan: loads, people and walls to add.",
        "footprint": [list(p) for p in plan.footprint],
        "height_m": height_m,
        "supplies": supplies,
        "returns": returns,
    }
    if obstacles:
        data["obstacles"] = obstacles
    if openings:
        data["openings"] = openings
    if level_z_m is not None:
        data["levels"] = [
            {
                "name": "Level 1",
                "z_m": level_z_m,
                "voids": [list(map(list, v)) for v in plan.voids],
            }
        ]
    return data


def room_text(data: dict, source: str, skipped: list[str]) -> str:
    """Return the room as commented YAML, after checking that it validates."""
    Room.model_validate(data)
    yaml = YAML(typ="rt", pure=True)
    yaml.width = 4096  # one item a line, however long
    yaml.indent(mapping=2, sequence=4, offset=2)
    out = StringIO()
    yaml.dump(_flow(data), out)
    header = [
        "# yaml-language-server: $schema=room.schema.json",
        f"# Imported from {source} by simulation.import_dxf. Review before running:",
        "# add people, heat_sources and external_walls (a plan doesn't hold them),",
        "# check each diffuser's flow and kind, and the obstacle and door heights.",
    ]
    header += [f"# Skipped: {item}" for item in skipped[:20]]
    return "\n".join(header) + "\n" + out.getvalue()


def _flow(node: Any) -> Any:
    if isinstance(node, dict):
        mapping = CommentedMap()
        for key, value in node.items():
            mapping[key] = _flow(value)
        return mapping
    if isinstance(node, list | tuple):
        seq = CommentedSeq(_flow(v) for v in node)
        if all(not isinstance(v, dict) for v in node) and _flat_or_points(node):
            seq.fa.set_flow_style()
        if all(isinstance(v, dict) for v in node):
            for item in seq:
                item.fa.set_flow_style()
        return seq
    if isinstance(node, float) and node.is_integer():
        return int(node)
    return node


def _flat_or_points(node: Any) -> bool:
    return all(
        isinstance(v, int | float)
        or (isinstance(v, list | tuple) and all(isinstance(w, int | float) for w in v))
        or (isinstance(v, list | tuple) and all(isinstance(w, list | tuple) for w in v))
        for v in node
    )


def import_dxf(
    path: Path,
    *,
    room_id: str,
    name: str,
    height_m: float,
    device_list: Path | None = None,
    layers: dict[str, str] | None = None,
    **options: Any,
) -> str:
    """Return a room file's text from a DXF plan (and a device list CSV)."""
    try:
        doc = ezdxf.readfile(path)
    except (OSError, ezdxf.DXFError) as error:
        raise DxfImportError(f"can't read {path.name}: {error}") from error
    devices = device_list.read_text() if device_list else None
    return _import(doc, path.name, room_id, name, height_m, devices, layers, options)


def import_dxf_text(
    text: str,
    source: str,
    *,
    room_id: str,
    name: str,
    height_m: float,
    **options: Any,
) -> str:
    """Return a room file's text from a DXF plan's text (an upload)."""
    try:
        doc = ezdxf.read(StringIO(text))
    except (ezdxf.DXFError, ValueError) as error:
        raise DxfImportError(f"can't read {source}: {error}") from error
    return _import(doc, source, room_id, name, height_m, None, None, options)


def _import(
    doc: Drawing,
    source: str,
    room_id: str,
    name: str,
    height_m: float,
    device_text: str | None,
    layers: dict[str, str] | None,
    options: dict[str, Any],
) -> str:
    plan = read_plan(doc, layers)
    devices = read_device_list(device_text) if device_text else None
    data = build_room(
        plan, room_id=room_id, name=name, height_m=height_m, devices=devices, **options
    )
    try:
        return room_text(data, source, plan.skipped)
    except ValueError as error:
        raise DxfImportError(f"the plan isn't a valid room: {error}") from error


def main() -> None:
    """Import a DXF plan from the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dxf", type=Path)
    parser.add_argument(
        "--height", type=float, required=True, help="Floor to ceiling, m"
    )
    parser.add_argument("--id", required=True)
    parser.add_argument("--name")
    parser.add_argument("--devices", type=Path, help="Device list CSV")
    parser.add_argument("--obstacle-height", type=float, default=1.1)
    parser.add_argument("--door-height", type=float, default=2.1)
    parser.add_argument(
        "--level", type=float, help="A level's slab top, m (VOIDS are its holes)"
    )
    parser.add_argument(
        "--layer", action="append", default=[], help="KIND=NAME, e.g. columns=S-COLS"
    )
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    layers = dict(item.split("=", 1) for item in args.layer)
    unknown = set(layers) - set(LAYERS)
    if unknown:
        parser.error(
            f"unknown layer kind {', '.join(sorted(unknown))}; use {', '.join(LAYERS)}"
        )
    try:
        text = import_dxf(
            args.dxf,
            room_id=args.id,
            name=args.name or args.id.replace("-", " ").capitalize(),
            height_m=args.height,
            device_list=args.devices,
            layers=layers,
            obstacle_height_m=args.obstacle_height,
            door_height_m=args.door_height,
            level_z_m=args.level,
        )
    except DxfImportError as error:
        raise SystemExit(f"Import failed: {error}") from error
    if args.output:
        args.output.write_text(text)
        print(f"Wrote {args.output}")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
