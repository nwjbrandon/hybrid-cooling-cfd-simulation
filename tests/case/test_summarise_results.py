import numpy as np
import pytest

from simulation.case.summarise_results import SolvedFields, summarise
from simulation.case.write_case import plan_case


@pytest.fixture
def plan(tmp_path, box_room):
    return plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")


def test_slices_and_summary(plan):
    cells = len(plan.selection.fluid)
    centres = plan.grid.centres()[plan.selection.fluid]
    fields = SolvedFields(
        air_c=20 + centres[:, 2],
        velocity=np.tile([0.2, 0.0, 0.0], (cells, 1)),
    )
    slices, summary = summarise(plan, fields, exhaust_c=22.0)
    nx, ny, nz = plan.grid.counts
    assert set(slices["plan"]) == {"0.6", "1.2", "1.8"}
    layer = slices["plan"]["1.2"]
    assert len(layer["temp"]) == nx * ny
    assert layer["temp"][0] == pytest.approx(21.125)
    assert None in slices["plan"]["0.6"]["temp"]  # the table
    assert len(slices["section"]["fields"]["temp"]) == nx * nz
    assert summary["cells"] == cells
    assert summary["heights"]["1.2"]["speed_m_s"]["max"] == pytest.approx(0.2)
    assert summary["energy"]["removed_w"] == round(1.2 * 1006 * 0.1 * 7)
    assert summary["occupied"]["pct_above_target"] == 0
