import numpy as np
import pytest

from simulation.comfort_table import cooling_effect

RH, MET, CLO = 60, 1.1, 0.7


@pytest.fixture(scope="module")
def sample():
    rng = np.random.default_rng(7)
    n = 6000
    return rng.uniform(19, 27, n), rng.uniform(22, 26, n), rng.uniform(0.0, 2.5, n)


def test_table_matches_direct_above_the_solver_failure_band(sample):
    air, radiant, speed = sample
    direct = cooling_effect(air, radiant, speed, RH, MET, CLO, method="direct")
    table = cooling_effect(air, radiant, speed, RH, MET, CLO, method="table")
    assert table.method == "table"
    clear = (speed >= 0.15) & ~direct.filled
    assert np.abs(table.ce - direct.ce)[clear].max() < 0.02
    assert (table.ce[speed <= 0.1] == 0).all()


def test_failures_are_filled_and_counted(sample):
    air, radiant, speed = sample
    result = cooling_effect(air, radiant, speed, RH, MET, CLO, method="direct")
    band = (speed > 0.1) & (speed < 0.14)
    assert result.filled[band].any()
    assert not result.filled[speed > 0.5].any()
    assert (result.ce[result.filled] >= 0).all()
    assert (result.ce[result.filled] <= result.ce[speed > 0.15].max()).all()


def test_auto_picks_direct_for_few_cells_and_table_for_many(sample):
    air, radiant, speed = sample
    few = cooling_effect(air[:50], radiant[:50], speed[:50] + 0.2, RH, MET, CLO)
    assert few.method == "direct"
    uniform = cooling_effect(air, np.full_like(air, 24.0), speed + 0.2, RH, MET, CLO)
    assert uniform.method == "table"


def test_still_air_has_no_cooling_effect():
    result = cooling_effect(
        np.array([25.0]), np.array([25.0]), np.array([0.1]), RH, MET, CLO
    )
    assert result.method == "none"
    assert result.ce[0] == 0
