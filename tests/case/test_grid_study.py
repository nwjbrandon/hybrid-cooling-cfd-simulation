import math

import pytest

from simulation.case.grid_study import gci, representative_size


@pytest.mark.parametrize(
    ("phi", "r21", "r32", "order", "extrapolated", "ea", "eext", "gci_fine"),
    [
        # Celik et al. (2008), Table 1: reattachment length, monotonic convergence.
        ((6.063, 5.972, 5.863), 1.5, 1.333, 1.53, 6.1685, 0.015, 0.017, 0.022),
        # Axial velocity at x/H = 8, y = 0.0526, p < 1.
        ((10.7880, 10.7250, 10.6050), 2.0, 2.143, 0.75, 10.8801, 0.006, 0.009, 0.011),
        # The same point with oscillatory convergence.
        ((6.0042, 5.9624, 6.0909), 2.0, 2.143, 1.51, 6.0269, 0.007, 0.004, 0.005),
    ],
)
def test_matches_celik_table_1(phi, r21, r32, order, extrapolated, ea, eext, gci_fine):
    result = gci(*phi, r21, r32)
    assert result.order == pytest.approx(order, abs=0.01)
    # Table 1 rounds p to two places, which moves its extrapolated value by up to 3e-4.
    assert result.extrapolated == pytest.approx(extrapolated, abs=5e-4)
    assert result.error_approx == pytest.approx(ea, abs=0.0006)
    assert result.error_extrapolated == pytest.approx(eext, abs=0.0006)
    assert result.gci_fine == pytest.approx(gci_fine, abs=0.0006)
    assert result.converged_order


def test_oscillatory_flag():
    assert gci(6.0042, 5.9624, 6.0909, 2.0, 2.143).oscillatory
    assert not gci(6.063, 5.972, 5.863, 1.5, 1.333).oscillatory


def test_identical_values_have_no_error():
    result = gci(1.0, 1.0, 1.0, 1.4, 1.4)
    assert result.gci_fine == 0
    assert math.isnan(result.order)


def test_representative_size():
    assert representative_size(96.0 * 3, 36_000) == pytest.approx(0.2)
