import pytest

from simulation.rooms import find_room
from simulation.sweep import (
    FLOW_TOLERANCE,
    estimate_lowest_flow,
    expand,
    fan_first,
    minimum_supply,
    passes,
    run_sweep,
)


def fake_summary(occupied_c: float, pmv: float = 0.0, run: str = "r") -> dict:
    return {
        "run": run,
        "occupied": {
            "air_c": {"mean": occupied_c},
            "pmv_adjusted": {"mean": pmv},
        },
        "energy": {"removed_w": 1000},
        "checks": [],
        "metrics": {"set_c": {"mean": occupied_c - 1}},
        "estimate": {"supply_c": 15.0},
    }


class Warming:
    """A room 26 °C at `threshold` m³/h, warmer below: a monotonic response."""

    def __init__(self, threshold: float = 2200):
        self.flows = []
        self.threshold = threshold

    def __call__(self, room, scenario, mesh, label):
        flow = scenario.supply_flow_m3_h
        self.flows.append(flow)
        return fake_summary(
            26 + (self.threshold - flow) / 500, run=f"run-{len(self.flows)}"
        )


def test_expand_one_and_two_inputs():
    assert expand({"fans_on": [0, 4]}) == [{"fans_on": 0}, {"fans_on": 4}]
    two = expand({"supply_flow_m3_h": [1, 2], "fans_on": [0, 4]})
    assert len(two) == 4
    assert {"supply_flow_m3_h": 2, "fans_on": 0} in two
    with pytest.raises(ValueError, match="clo"):
        expand({"clo": [0.5]})
    with pytest.raises(ValueError, match="one or two"):
        expand({"fans_on": [0], "supply_c": [15], "people": [1]})


def test_sweep_runs_each_point_with_its_inputs():
    room = find_room("office-level-6")
    seen = []

    def run(room, scenario, mesh, label):
        seen.append((scenario.fans_on, mesh, label))
        return fake_summary(24)

    points = run_sweep(
        room, room.default_scenario(), {"fans_on": [0, 4]}, "coarse", run
    )
    assert [p.inputs for p in points] == [{"fans_on": 0}, {"fans_on": 4}]
    assert seen == [(0, "coarse", "fans_on 0"), (4, "coarse", "fans_on 4")]
    assert points[0].result()["passes"]


def test_passes():
    assert passes(fake_summary(25.9, 0.4))
    assert not passes(fake_summary(26.1, 0.4))
    assert not passes(fake_summary(25.0, 0.6))
    red = fake_summary(24) | {"checks": [{"kind": "fan", "name": "F", "status": "red"}]}
    assert not passes(red)


def test_estimate_bracket_is_where_the_mixed_room_reaches_26():
    room = find_room("office-level-6")
    scenario = room.default_scenario()
    from simulation.energy_balance import zone_energy_balance
    from simulation.loads import resolve_loads

    flow = estimate_lowest_flow(room, scenario)
    assert flow < scenario.supply_flow_m3_h
    at = scenario.model_copy(update={"supply_flow_m3_h": flow})
    assert zone_energy_balance(resolve_loads(room, at)).room_c == pytest.approx(
        26, abs=0.01
    )


def test_minimum_supply_bisects_within_tolerance():
    room = find_room("office-level-6")
    scenario = room.default_scenario()
    run = Warming()
    found = minimum_supply(room, scenario, "coarse", run, max_runs=8)
    assert found.minimum_m3_h >= 2200
    assert found.minimum_m3_h - 2200 <= FLOW_TOLERANCE * scenario.supply_flow_m3_h + 1
    assert run.flows[0] == scenario.supply_flow_m3_h
    assert len(run.flows) <= 8
    saved = found.fan_energy_saved_pct()
    assert saved == pytest.approx(
        100 * (1 - (found.minimum_m3_h / scenario.supply_flow_m3_h) ** 3), abs=0.1
    )


def test_minimum_supply_stops_after_max_runs():
    room = find_room("office-level-6")
    found = minimum_supply(room, room.default_scenario(), "coarse", Warming(), 3)
    assert len(found.points) == 3


def test_minimum_supply_when_the_current_supply_fails():
    room = find_room("office-level-6")

    def hot(room, scenario, mesh, label):
        return fake_summary(27)

    found = minimum_supply(room, room.default_scenario(), "coarse", hot)
    assert found.minimum_m3_h is None
    assert found.fan_energy_saved_pct() is None


def test_fan_first_pairs_targets_and_fans():
    room = find_room("office-level-6")
    seen = {}

    def run(room, scenario, mesh, label):
        seen[label] = (scenario.target_room_c, scenario.fans_on)
        return fake_summary(scenario.target_room_c)

    result = fan_first(room, room.default_scenario(), "coarse", run)
    assert seen == {
        "fan-first, fans off": (24.0, 0),
        "fan-first, fans on": (26.5, len(room.fans)),
    }
    assert result["difference"]["set_c"] == pytest.approx(2.5)
    assert result["difference"]["fan_power_w"] == sum(f.power_w for f in room.fans)


def test_sample_sweep_file_expands():
    from pathlib import Path

    from ruamel.yaml import YAML

    sweep = Path(__file__).parent.parent / "sweeps/office-flow.yaml"
    spec = YAML(typ="safe").load(sweep.read_text())
    assert len(expand(spec["vary"])) == 6
    assert find_room(spec["room"])
