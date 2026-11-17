import numpy as np
import pytest

from simulation.humidity import (
    humidity_ratio,
    local_rh,
    relative_humidity,
    saturation_pa,
)


def test_saturation_and_round_trip():
    assert saturation_pa(20) == pytest.approx(2338, rel=0.005)  # tables: 2339 Pa
    w = humidity_ratio(24, 60)
    assert w == pytest.approx(0.0112, abs=0.0002)
    assert relative_humidity(24, w) == pytest.approx(60)


def test_local_rh_keeps_the_design_mean():
    air = np.full(4, 24.0)
    moisture = np.array([0.0, 0.0, 1.0, 1.0])  # g/kg above supply
    rh = local_rh(air, moisture, 60, np.ones(4, dtype=bool))
    assert rh.mean() == pytest.approx(60, abs=0.2)
    assert rh[2] > rh[0]
