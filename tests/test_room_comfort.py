import warnings

import numpy as np
import pytest
from pythermalcomfort.models import pmv_ppd_iso

from simulation.room_comfort import room_comfort


def test_still_air_matches_iso_7730():
    # At 1.2 met, 0.04 m/s of air is 0.1 m/s relative to the body, as in ISO 7730.
    result = room_comfort([22, 27], [22, 27], [0.04, 0.04], 60, 1.2, 0.5)
    assert result.pmv == pytest.approx([-0.75, 0.77], abs=0.02)
    assert result.pmv_adjusted == pytest.approx(result.pmv, abs=0.02)


def test_plain_pmv_uses_relative_speed():
    result = room_comfort(26, 26, 0.5, 60, 1.1, 0.5)
    expected = pmv_ppd_iso(
        tdb=26, tr=26, vr=0.53, rh=60, met=1.1, clo=0.5, limit_inputs=False
    )
    assert result.pmv[()] == pytest.approx(expected.pmv, abs=0.01)


def test_speed_lowers_adjusted_pmv_when_warm():
    still, moving = room_comfort([28, 28], 28, [0.1, 1.0], 60, 1.1, 0.5).pmv_adjusted
    assert moving < still - 0.5


def test_scores_arrays():
    result = room_comfort(np.full(50, 24.0), 24.0, np.linspace(0, 2, 50), 50, 1.1, 0.5)
    assert result.pmv.shape == (50,)
    assert np.isfinite(result.pmv_adjusted).all()


def test_still_cells_are_scored_at_their_own_speed():
    # The bug (C29): adjusted PMV scored still cells at 0.1 m/s.
    result = room_comfort([26, 26], 26, [0.0, 0.05], 60, 1.1, 0.5)
    assert result.pmv_adjusted == pytest.approx(result.pmv, abs=1e-9)
    assert (result.cooling_effect == 0).all()


def test_adjusted_pmv_matches_pythermalcomfort_ashrae_oracle():
    from pythermalcomfort.environment import v_relative
    from pythermalcomfort.models import pmv_ppd_ashrae

    grid = np.meshgrid(
        np.arange(20, 30.1, 1.0),
        np.arange(22, 31.1, 3.0),
        [0.0, 0.05, 0.08, 0.1, 0.15, 0.2, 0.4, 0.8, 1.2, 1.8],
        indexing="ij",
    )
    air, radiant, speed = (g.ravel() for g in grid)
    mine = room_comfort(air, radiant, speed, 60, 1.1, 0.7, ce_method="direct")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the oracle warns where its solver fails
        oracle = pmv_ppd_ashrae(
            tdb=air,
            tr=radiant,
            vr=v_relative(speed, 1.1),
            rh=60,
            met=1.1,
            clo=0.7,
            model="55-2023",
            limit_inputs=False,
            round_output=False,
        )
    difference = np.abs(mine.pmv_adjusted - oracle.pmv)
    assert difference[~mine.ce_filled].max() < 0.01
    # Where pythermalcomfort's solver fails (just above 0.1 m/s) it returns no cooling
    # effect; ours fills it in from 0 at 0.1 m/s, a small, deliberate difference.
    assert mine.ce_filled.any()
    assert difference[mine.ce_filled].max() < 0.1


def test_validity_masks():
    speeds = [0.5, 1.5, 2.5]
    result = room_comfort([25, 25, 25], 25, speeds, 60, 1.1, 0.7)
    assert result.iso_valid.tolist() == [True, False, False]  # ISO 7730: up to 1 m/s
    assert result.ashrae_valid.tolist() == [True, True, False]  # ASHRAE 55: up to 2 m/s
    uncontrolled = room_comfort(
        [25] * 3, 25, speeds, 60, 1.1, 0.7, fans_controlled=False
    )
    assert uncontrolled.ashrae_valid.tolist() == [True, False, False]  # 0.8 m/s
    hot = room_comfort([33, 33], 33, [0.05, 0.05], 60, 1.1, 0.7)
    assert not hot.iso_valid.any()  # ISO air temperature only to 30 °C
    assert hot.ashrae_valid.all()
    cold = room_comfort(15, 15, 0.05, 60, 1.1, 0.5)
    assert not cold.iso_valid[()]  # PMV below -2
