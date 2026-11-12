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
