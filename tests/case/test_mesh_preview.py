import gzip
import json

import pytest

from simulation.case.mesh_preview import (
    AIR,
    FAN,
    MESH_FILE,
    REMOVED,
    cell_kinds,
    write_mesh_preview,
)
from simulation.case.write_case import plan_case


@pytest.fixture
def plan(tmp_path, box_room):
    return plan_case(tmp_path / "case", box_room, box_room.default_scenario(), "coarse")


def test_cell_kinds(plan):
    kinds = cell_kinds(plan)
    assert (kinds[plan.selection.fluid] != REMOVED).all()
    assert (kinds == REMOVED).sum() == plan.grid.cell_count - len(plan.selection.fluid)
    fan_zones = [
        z for z in plan.selection.devices.momentum if z.name.startswith("fan_")
    ]
    assert fan_zones
    for zone in fan_zones:
        assert (kinds[zone.labels] == FAN).all()
    assert (kinds == AIR).any()


def test_preview_before_and_after_meshing(tmp_path, plan):
    write_mesh_preview(plan, tmp_path)
    preview = _read_gz(tmp_path / MESH_FILE)
    assert preview["patches"] is None
    assert preview["grid"]["counts"] == list(plan.grid.counts)
    assert len(preview["grid"]["z"]) == plan.grid.counts[2] + 1
    assert set(preview["layers"]) == {"0.6", "1.2", "1.8", "section"}
    nx, ny, _ = plan.grid.counts
    assert len(preview["layers"]["1.2"]) == nx * ny
    kinds = [s["kind"] for s in preview["sources"]]
    assert kinds.count("wall") == 2  # the wall's opaque part and its glazing
    assert "sun" in kinds
    assert "radiant" in kinds
    people = next(s for s in preview["sources"] if s["kind"] == "people")
    assert people["radiant_w"] == pytest.approx(0.7 * people["watts"], abs=0.1)
    assert preview["thrust_fans"][0]["thrust_n"] > 0
    assert not preview["thrust_fans"][0]["calibrated"]
    assert any(d["name"].startswith("supply_0_jet") for d in preview["devices"])
    assert any("uncalibrated" in w for w in preview["warnings"])
    write_mesh_preview(plan, tmp_path, {"supply_0": 4, "outlet": 4})
    assert _read_gz(tmp_path / MESH_FILE)["patches"]["supply_0"] == 4


def _read_gz(path):
    with gzip.open(path, "rt") as file:
        return json.load(file)
