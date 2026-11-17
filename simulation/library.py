"""The equipment library: real diffusers and fans a room can name by `model:` (part 07).

Items live in `library/diffusers/*.yaml` and `library/fans/*.yaml`, each with
the source it was read from in its comments. A room's supply or fan names one
with `model:` and anything it also sets wins over the library (`apply_model`).
Vendor-neutral by design: items from any maker, with their published data and
nothing invented; a missing value stays missing.
"""

from functools import cache
from pathlib import Path

import numpy as np
from ruamel.yaml import YAML

LIBRARY_DIR = Path(__file__).resolve().parent.parent / "library"
KINDS = ("diffusers", "fans", "components")
SUPPLY_FIELDS = ("kind", "effective_area_m2")
FAN_FIELDS = ("kind", "diameter_m", "speeds")


@cache
def library(folder: Path = LIBRARY_DIR) -> dict[str, dict[str, dict]]:
    """Return every library item by kind and model name."""
    items: dict[str, dict[str, dict]] = {kind: {} for kind in KINDS}
    for kind in KINDS:
        for path in sorted((folder / kind).glob("*.yaml")):
            item = YAML(typ="safe").load(path.read_text())
            if item.get("model") != path.stem:
                raise ValueError(f"{path.name}: model must be {path.stem}")
            items[kind][path.stem] = item
    return items


def find_item(kind: str, model: str) -> dict:
    """Return one library item, or say which models exist."""
    items = library()[kind]
    if model not in items:
        raise KeyError(
            f"No {kind[:-1]} model {model}; the library has {', '.join(sorted(items))}"
        )
    return items[model]


def apply_model(kind: str, data: dict) -> dict:
    """Return a room item's fields with its library model's filled in underneath."""
    model = data.get("model")
    if not model:
        return data
    item = find_item(kind, model)
    fields = SUPPLY_FIELDS if kind == "diffusers" else FAN_FIELDS
    defaults = {f: item[f] for f in fields if item.get(f) is not None}
    return defaults | data


def catalogue_throw_m(model: str, flow_l_s: float, neck_mm: int | None = None) -> dict:
    """Return the catalogue throw at each terminal velocity for a flow, interpolated.

    Raises:
        ValueError: The item has no throw table, or the flow is outside it.
    """
    item = find_item("diffusers", model)
    necks = item.get("necks")
    if not necks:
        raise ValueError(f"{model} has no throw table")
    neck = next((n for n in necks if n["neck_mm"] == neck_mm), None) or min(
        necks,
        key=lambda n: abs(np.median([r[0] for r in n["rows"]]) - flow_l_s),
    )
    rows = np.asarray(neck["rows"], dtype=float)
    if not rows[0, 0] <= flow_l_s <= rows[-1, 0]:
        raise ValueError(f"{flow_l_s:g} L/s is outside {model}'s table")
    return {
        velocity: float(np.interp(flow_l_s, rows[:, 0], rows[:, 2 + i]))
        for i, velocity in enumerate(item["terminal_velocities_m_s"])
    }
