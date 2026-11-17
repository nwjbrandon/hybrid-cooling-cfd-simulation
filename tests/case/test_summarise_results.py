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
    # Air at 20 °C plus 1 K per metre: the first cell holds 20 + its centre height.
    z = plan.grid.lines(2)
    k = int(np.searchsorted(z, 1.2, side="right")) - 1
    assert layer["temp"][0] == pytest.approx(20 + (z[k] + z[k + 1]) / 2, abs=1e-3)
    assert None in slices["plan"]["0.6"]["temp"]  # the table
    assert len(slices["section"]["fields"]["temp"]) == nx * nz
    assert summary["cells"] == cells
    assert summary["heights"]["1.2"]["speed_m_s"]["max"] == pytest.approx(0.2)
    assert summary["energy"]["removed_w"] == round(1.2 * 1006 * 0.1 * 7)
    assert summary["occupied"]["pct_above_target"] == 0


def test_out_of_range_cells_are_hatched_and_shared(plan):
    cells = len(plan.selection.fluid)
    centres = plan.grid.centres()[plan.selection.fluid]
    # A fan jet: 1.5 m/s in half the room, still air in the other half.
    jet = centres[:, 0] < 2
    velocity = np.zeros((cells, 3))
    velocity[jet, 2] = -1.5
    fields = SolvedFields(air_c=np.full(cells, 24.0), velocity=velocity)
    slices, summary = summarise(plan, fields, exhaust_c=22.0)
    occupied = summary["occupied"]
    iso, ashrae = occupied["pmv_iso"], occupied["pmv_ashrae"]
    assert 30 < iso["pct_out_of_range"] < 70  # over 1 m/s: outside ISO 7730
    assert ashrae["pct_out_of_range"] == 0  # under 2 m/s: inside ASHRAE 55
    assert iso["pct_a"] <= iso["pct_b"] <= iso["pct_c"] <= 100 - iso["pct_out_of_range"]
    layer = slices["plan"]["1.2"]
    hatched = [
        t is not None and p is None
        for t, p in zip(layer["temp"], layer["pmv"], strict=True)
    ]
    assert any(hatched)
    assert summary["comfort"]["pmv"] == "ISO 7730"
    assert summary["comfort"]["pmv_adjusted"] == "ASHRAE 55-2023, elevated air speed"


def test_no_comfort_share_above_the_occupied_zone(tmp_path, box_room):
    tall = box_room.model_copy(update={"height_m": 3.2})
    plan = plan_case(tmp_path, tall, tall.default_scenario(), "coarse")
    cells = len(plan.selection.fluid)
    fields = SolvedFields(air_c=np.full(cells, 24.0), velocity=np.zeros((cells, 3)))
    _, summary = summarise(plan, fields, exhaust_c=22.0)
    above = summary["heights"]["2.5"]
    assert above["above_occupied_zone"]
    assert "pmv_iso" not in above
    assert "pct_pmv_adjusted_within_0_5" not in above
    assert "pmv_iso" in summary["heights"]["1.2"]


def test_mrt_per_point_and_metrics(plan):
    cells = len(plan.selection.fluid)
    fields = SolvedFields(
        air_c=np.full(cells, 23.0),
        velocity=np.tile([0.15, 0.0, 0.0], (cells, 1)),
        k=np.full(cells, 1e-3),
    )
    slices, summary = summarise(plan, fields, exhaust_c=22.0)
    layer = slices["plan"]["1.2"]
    nx = plan.grid.counts[0]
    mrt = np.array([np.nan if v is None else v for v in layer["mrt"]])
    # The box room's edge 0 (y = 0) faces 33 °C outdoors with glazing: warmer surfaces.
    near_wall = np.nanmean(mrt[:nx])
    mid_room = np.nanmean(mrt[len(mrt) // 2 : len(mrt) // 2 + nx])
    assert near_wall > mid_room > 23
    metrics = summary["metrics"]
    assert metrics["draught"]["scored"]
    assert metrics["head_ankle"]["max_k"] == pytest.approx(0)
    assert metrics["mrt_c"]["mean"] > 23
    assert metrics["set_c"]["mean"] > 15
    assert 0 <= metrics["adpi_pct"] <= 100
    assert {"vertical_max_k", "horizontal_max_k"} <= set(metrics["asymmetry"])
    assert any(f["surface"] == "sunlit floor" for f in metrics["floor"])
    assert summary["radiant_c"] == pytest.approx(metrics["mrt_c"]["mean"], abs=0.01)


def test_only_supplies_above_the_occupied_zone_dump():
    from types import SimpleNamespace

    import numpy as np

    from simulation.case.summarise_results import _devices

    def supply(name, z):
        return SimpleNamespace(name=name, centre=(1.0, 1.0, z), size=(0.6, 0.6, 0.0))

    centres = np.array([[1.0, 1.0, 1.0], [1.2, 1.0, 1.0], [5.0, 5.0, 1.0]])
    values = {
        "temp": np.array([18.0, 18.0, 26.0]),
        "speed": np.array([0.5, 0.5, 0.1]),
        "dr": np.array([10.0, 10.0, 0.0]),
        "pmv_adjusted": np.zeros(3),
    }
    plan = SimpleNamespace(
        loads=SimpleNamespace(
            supplies=[supply("Ceiling", 3.0), supply("Tile", 0.0)], fans=[]
        )
    )
    result = {
        s["name"]: s["dumping"] for s in _devices(plan, centres, values)["supplies"]
    }
    assert result == {"Ceiling": True, "Tile": False}


def test_stratification_profile_and_roof_space(tmp_path, box_room):
    # 20 °C plus 1 K per metre: each band's mean is 20 plus its middle height.
    plan = plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")
    centres = plan.grid.centres()[plan.selection.fluid]
    fields = SolvedFields(
        air_c=20 + centres[:, 2], velocity=np.tile([0.1, 0, 0], (len(centres), 1))
    )
    _, summary = summarise(plan, fields, exhaust_c=22.0)
    profile = summary["stratification"]["profile"]
    assert profile[0][0] == 0.25
    assert all(abs(t - (20 + z)) < 0.1 for z, t in profile)
    assert "roof_space_c" not in summary["stratification"]  # a 2.5 m room

    hall = box_room.model_copy(update={"height_m": 8.0})
    hall = hall.model_copy(
        update={
            "supplies": [
                s.model_copy(update={"centre": (1, 1.5, 8.0)}) for s in hall.supplies
            ],
            "returns": [
                r.model_copy(update={"centre": (3.5, 1.5, 8.0)}) for r in hall.returns
            ],
        }
    )
    plan = plan_case(tmp_path / "hall", hall, hall.default_scenario(), "coarse")
    centres = plan.grid.centres()[plan.selection.fluid]
    fields = SolvedFields(
        air_c=20 + centres[:, 2], velocity=np.tile([0.1, 0, 0], (len(centres), 1))
    )
    slices, summary = summarise(plan, fields, exhaust_c=22.0)
    strat = summary["stratification"]
    assert strat["band_m"] == 1.0
    assert strat["roof_space_c"] == pytest.approx(27.0, abs=0.15)  # 6 to 8 m
    assert strat["difference_k"] > 5
    assert {"5", "4", "7"} <= set(slices["plan"])  # tall-room slices
