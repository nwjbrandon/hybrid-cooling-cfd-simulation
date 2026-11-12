import numpy as np
import pytest

from simulation.case.steady_state import (
    energy_error_pct,
    exhaust_c,
    heat_removed_w,
    is_settled,
)
from simulation.loads import SupplyLoad

SUPPLY = [SupplyLoad("s", (0, 0, 3), (1, 1, 0), 0.1, 15.0)]


def _history(values_c, start=0):
    iterations = np.arange(start, start + 10 * len(values_c), 10)
    return np.column_stack([iterations, np.asarray(values_c) + 273.15])


def test_heat_removed_and_error():
    assert heat_removed_w(25, SUPPLY) == pytest.approx(1207.2)
    assert energy_error_pct(25, SUPPLY, 1207.2) == pytest.approx(0)
    assert energy_error_pct(25, SUPPLY, 0) == 0


def test_exhaust_averages_the_window():
    history = _history([30] * 50 + [20] * 50)
    assert exhaust_c(history, window=400) == pytest.approx(20)


def test_settled_needs_iterations_band_and_balance():
    steady = _history([25.0] * 300)
    assert is_settled(steady, SUPPLY, 1207.2)
    assert not is_settled(steady[:100], SUPPLY, 1207.2)
    assert not is_settled(steady, SUPPLY, 2000)
    wobbly = _history(25 + np.sin(np.arange(300)), 0)
    assert not is_settled(wobbly, SUPPLY, 1207.2)


def test_empty_history():
    assert not is_settled(np.empty((0, 2)), SUPPLY, 1.0)
    with pytest.raises(ValueError, match="No outlet"):
        exhaust_c(np.empty((0, 2)))
