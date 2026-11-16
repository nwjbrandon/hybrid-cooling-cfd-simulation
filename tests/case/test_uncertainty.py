import numpy as np
import pytest

from simulation.case.uncertainty import latin_hypercube, sampled_inputs, spread


def test_latin_hypercube_hits_each_stratum_once():
    points = latin_hypercube(8, 3, seed=1)
    assert points.shape == (8, 3)
    assert (np.abs(points) <= 1).all()
    for column in points.T:
        strata = np.floor((column + 1) / 2 * 8).astype(int)
        assert sorted(strata.tolist()) == list(range(8))


def test_samples_stay_within_the_spreads(box_room):
    scenario = box_room.default_scenario()
    cases = sampled_inputs(box_room, scenario, 8, seed=3, flow_spread=0.2)
    assert len(cases) == 8
    for room, sampled, factors in cases:
        assert 0.8 <= factors["flow_factors"][0] <= 1.2
        assert room.supplies[0].flow_m3_h == pytest.approx(
            360 * factors["flow_factors"][0], rel=1e-3
        )
        assert sampled.supply_flow_m3_h == pytest.approx(room.supplies[0].flow_m3_h)
        assert 0.9 <= factors["heat_factor"] <= 1.1
        assert sampled.lights_w == pytest.approx(
            scenario.lights_w * factors["heat_factor"], rel=1e-3
        )
        assert abs(sampled.outdoor_c - scenario.outdoor_c) <= 1.0
    flows = [c[0].supplies[0].flow_m3_h for c in cases]
    assert max(flows) - min(flows) > 0.2 * 360


def test_spread():
    summaries = [
        {
            "occupied": {
                "air_c": {"mean": t},
                "speed_m_s": {"max": 1.0},
                "pmv_adjusted": {"mean": -0.5},
                "pct_pmv_adjusted_within_0_5": 50.0,
            },
            "exhaust_c": t + 1,
        }
        for t in (22.0, 23.0, 24.0)
    ]
    result = spread(summaries)
    assert result["occupied_air_c"] == {
        "mean": 23.0,
        "min": 22.0,
        "max": 24.0,
        "std": 1.0,
    }
