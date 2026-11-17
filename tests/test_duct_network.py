import math

import pytest

from simulation.duct_models import DuctNetwork
from simulation.duct_network import (
    balance,
    friction_factor,
    hydraulic_diameter_m,
    solve,
)


def four_outlets(trunk=(0.4, 0.3)) -> DuctNetwork:
    segments, previous = [], "fan"
    for i in range(4):
        node = f"n{i}"
        segments.append(
            {
                "from": previous,
                "to": node,
                "length_m": 4,
                "size": list(trunk),
                "fittings": [{"kind": "tee_straight", "k": 0.2}],
            }
        )
        segments.append(
            {
                "from": node,
                "to": f"D{i + 1}",
                "length_m": 2,
                "diameter_m": 0.25,
                "terminal": True,
                "fittings": [
                    {"kind": "tee_branch", "k": 1.0},
                    {"kind": "diffuser", "k": 1.5},
                ],
            }
        )
        previous = node
    return DuctNetwork.model_validate({"segments": segments})


def test_straight_duct_against_hand_darcy_weisbach():
    network = DuctNetwork.model_validate(
        {
            "segments": [
                {
                    "from": "fan",
                    "to": "D1",
                    "length_m": 10,
                    "diameter_m": 0.3,
                    "terminal": True,
                }
            ]
        }
    )
    q, d = 0.2, 0.3
    v = q / (math.pi * d**2 / 4)
    f = friction_factor(v * d / 1.5e-5, 0.00009 / d)
    expected = f * 10 / d * 0.5 * 1.2 * v**2
    result = solve(network, q)
    assert result.fan_pa == pytest.approx(expected, rel=1e-4)
    assert result.terminal_m3_s["D1"] == pytest.approx(q)


def test_friction_factor_laminar_and_turbulent():
    assert friction_factor(1000, 0) == pytest.approx(0.064)
    # Smooth pipe at Re 1e5: Colebrook gives 0.0180
    assert friction_factor(1e5, 0) == pytest.approx(0.0180, rel=0.02)


def test_rectangular_hydraulic_diameter():
    network = four_outlets()
    assert hydraulic_diameter_m(network.segments[0]) == pytest.approx(2 * 0.12 / 0.7)


def test_four_outlets_split_unevenly_first_lowest():
    result = solve(four_outlets(), 1.0)
    flows = [result.terminal_m3_s[f"D{i}"] for i in range(1, 5)]
    assert sum(flows) == pytest.approx(1.0)
    assert flows == sorted(flows)  # the first outlet gets least [MED]
    assert flows[0] < 0.9 * 0.25


def test_dampers_balance_within_ten_percent():
    design = {f"D{i}": 0.25 for i in range(1, 5)}
    balanced = balance(four_outlets(), design)
    flows = solve(balanced, 1.0).terminal_m3_s
    assert max(flows.values()) / min(flows.values()) - 1 <= 0.1
    dampers = [
        f.k
        for s in balanced.segments
        if s.terminal
        for f in s.fittings
        if f.kind == "damper"
    ]
    assert dampers
    assert all(0 <= k < 10 for k in dampers)


def test_fan_curve_sets_the_total():
    network = four_outlets((0.6, 0.4)).model_copy(
        update={"fan_curve": [(0, 120.0), (3600, 40.0), (5400, 0.0)]}
    )
    result = solve(network)
    total = sum(result.terminal_m3_s.values()) * 3600
    # On the curve: the fan's pressure matches its flow
    expected_pa = (
        120 - (120 - 40) * total / 3600 if total <= 3600 else 40 * (5400 - total) / 1800
    )
    assert result.fan_pa == pytest.approx(expected_pa, abs=0.5)


def test_fast_ducts_are_flagged():
    result = solve(four_outlets(), 1.0)
    assert any("noisy" in w for w in result.warnings)
    assert result.max_speed_m_s > 5
