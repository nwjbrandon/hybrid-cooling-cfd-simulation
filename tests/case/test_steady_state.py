import numpy as np
import pytest

from simulation.case.steady_state import (
    Monitors,
    assess,
    energy_error_pct,
    exhaust_c,
    heat_removed_w,
    mass_error_pct,
)
from simulation.loads import SupplyLoad

SUPPLY = [SupplyLoad("s", (0, 0, 3), (1, 1, 0), 0.1, 15.0)]
ADDED_W = 1207.2  # removed by 0.1 m³/s warming from 15 to 25 °C


def _history(values_c, start=0):
    iterations = np.arange(start, start + 10 * len(values_c), 10)
    return np.column_stack([iterations, np.asarray(values_c) + 273.15])


def _flows(n, supply=0.1, returns=0.1):
    iterations = np.arange(0, 10 * n, 10)
    return (
        np.column_stack([iterations, np.full(n, -supply)]),
        np.column_stack([iterations, np.full(n, returns)]),
    )


def _monitors(n, temps_c, speeds):
    iterations = np.arange(0, 10 * n, 10).astype(float)
    return Monitors(iterations, np.asarray(temps_c) + 273.15, np.asarray(speeds))


def test_heat_removed_and_error():
    assert heat_removed_w(25, SUPPLY) == pytest.approx(1207.2)
    assert energy_error_pct(25, SUPPLY, 1207.2) == pytest.approx(0)
    assert energy_error_pct(25, SUPPLY, 0) == 0


def test_exhaust_averages_the_window():
    history = _history([30] * 50 + [20] * 50)
    assert exhaust_c(history, window=400) == pytest.approx(20)


def test_mass_error():
    supply, returns = _flows(5, 0.1, 0.1002)
    assert mass_error_pct(supply, returns) == pytest.approx(0.2)
    assert mass_error_pct(np.zeros((0, 2)), returns) is None


def _steady(n=200, temp=24.0, speed=0.3):
    return _monitors(n, np.full((n, 3), temp), np.full((n, 3), speed))


def test_settles_when_every_criterion_holds():
    n = 200
    supply, returns = _flows(n)
    check = assess(_history([25.0] * n), _steady(n), supply, returns, SUPPLY, ADDED_W)
    assert check.decision == "settled"
    assert check.monitors_steady
    assert abs(check.energy_pct) < 1
    assert not check.unsteady


def test_not_before_1500_iterations():
    n = 100
    supply, returns = _flows(n)
    check = assess(_history([25.0] * n), _steady(n), supply, returns, SUPPLY, ADDED_W)
    assert check.decision == "continue"


def test_energy_must_balance_within_1_pct():
    n = 200
    supply, returns = _flows(n)
    # 25.2 °C exhaust removes 2 % more heat than was added.
    check = assess(_history([25.2] * n), _steady(n), supply, returns, SUPPLY, ADDED_W)
    assert check.decision == "continue"
    assert check.energy_pct == pytest.approx(2.0, abs=0.01)


def test_mass_must_balance_within_0_1_pct():
    n = 200
    supply, returns = _flows(n, 0.1, 0.1005)
    check = assess(_history([25.0] * n), _steady(n), supply, returns, SUPPLY, ADDED_W)
    assert check.decision == "continue"


def test_monitor_temperature_swing_blocks_settling():
    n = 200
    supply, returns = _flows(n)
    temps = np.full((n, 3), 24.0)
    temps[-5:, 1] = 24.2  # one point jumps 0.2 K in the last 200 iterations
    check = assess(
        _history([25.0] * n),
        _monitors(n, temps, np.full((n, 3), 0.3)),
        supply,
        returns,
        SUPPLY,
        ADDED_W,
    )
    assert not check.monitors_steady
    assert check.oscillation_k == pytest.approx(0.1)  # amplitude: half the 0.2 K jump


def test_nearly_still_air_uses_the_speed_floor():
    n = 200
    supply, returns = _flows(n)
    speeds = np.full((n, 3), 0.05)
    speeds[::2, 0] = 0.055  # 10 % of a slow speed, but under 0.01 m/s
    check = assess(
        _history([25.0] * n),
        _monitors(n, np.full((n, 3), 24.0), speeds),
        supply,
        returns,
        SUPPLY,
        ADDED_W,
    )
    assert check.monitors_steady


def test_oscillating_without_trend_switches_to_averaging():
    n = 250  # 2,500 iterations
    supply, returns = _flows(n)
    wobble = 24.0 + 0.4 * np.sin(np.arange(n) / 3.0)
    temps = np.column_stack([wobble, wobble, wobble])
    check = assess(
        _history([25.0] * n),
        _monitors(n, temps, np.full((n, 3), 0.3)),
        supply,
        returns,
        SUPPLY,
        ADDED_W,
    )
    assert not check.trending
    assert check.decision == "average"
    assert check.oscillation_k == pytest.approx(0.4, abs=0.03)  # amplitude
    assert check.unsteady  # amplitude over 0.3 K


def test_drifting_keeps_going():
    n = 250
    supply, returns = _flows(n)
    drift = np.linspace(22, 24, n)
    temps = np.column_stack([drift, drift, drift])
    check = assess(
        _history([25.0] * n),
        _monitors(n, temps, np.full((n, 3), 0.3)),
        supply,
        returns,
        SUPPLY,
        ADDED_W,
    )
    assert check.trending
    assert check.decision == "continue"
