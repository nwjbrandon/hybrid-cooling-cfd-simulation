import math

import pytest

from simulation.fan_calibration import centreline_speed, thrust_from_centreline


def test_thrust_formula_keeps_pi_over_4():
    # 1.08 m/s at 1.5 m (the consultant's peak at 1.2 m, 1.5 m below the fans).
    thrust = thrust_from_centreline(1.08, 1.5)
    assert thrust == pytest.approx(1.2 * math.pi / 4 * (1.08 * 1.5 / 5.8) ** 2)
    assert thrust == pytest.approx(0.0735, abs=1e-4)
    assert centreline_speed(thrust, 1.5) == pytest.approx(1.08)


def test_rejects_nonsense():
    with pytest.raises(ValueError, match="positive"):
        thrust_from_centreline(0, 1.5)
