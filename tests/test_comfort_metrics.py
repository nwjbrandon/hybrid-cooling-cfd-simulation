import numpy as np
import pytest

from simulation.comfort_metrics import (
    SINGAPORE_LIMITS,
    adpi_pct,
    draught_rate,
    floor_dissatisfied,
    operative_c,
    shares,
    solar_mrt_rise_k,
    vertical_dissatisfied,
)


def test_draught_rate_by_hand():
    # 23 °C, 0.2 m/s, Tu 40 %: 11 x 0.15^0.62 x (0.37 x 0.2 x 40 + 3.14) = 20.7 %
    k = 1.5 * (0.40 * 0.2) ** 2
    assert draught_rate(23, 0.2, k) == pytest.approx(20.7, abs=0.05)
    assert draught_rate(23, 0.04, k) == pytest.approx(0)  # below 0.05 m/s
    assert np.isnan(draught_rate(23, 1.2, k))  # a fan jet: not scored
    assert np.isnan(draught_rate(28, 0.2, k))  # outside 20 to 26 °C


def test_vertical_and_floor_dissatisfied():
    assert vertical_dissatisfied(3.0) == pytest.approx(100 / (1 + np.exp(5.76 - 2.568)))
    assert vertical_dissatisfied(3.0) < 5  # category B's 3 K is under 5 %
    assert floor_dissatisfied(24.0) == pytest.approx(
        5.53, abs=0.01
    )  # minimum near 24 °C
    assert floor_dissatisfied(15.0) > floor_dissatisfied(24.0)


def test_operative_and_adpi():
    assert operative_c(24, 28, 0.1) == pytest.approx(26)
    assert operative_c(24, 28, 0.7) == pytest.approx(0.7 * 24 + 0.3 * 28)
    assert adpi_pct([24, 24, 26, 24], [0.1, 0.5, 0.1, 0.2], control_c=24) == 50.0


def test_shares_count_out_of_range():
    result = shares(np.array([5.0, 15.0, 25.0, np.nan]), (10, 20, 30))
    assert result == {
        "pct_a": 25.0,
        "pct_b": 50.0,
        "pct_c": 75.0,
        "pct_out_of_range": 25.0,
    }


def test_solar_rise_and_no_guessed_singapore_limits():
    assert solar_mrt_rise_k(400) == pytest.approx(0.25 * 0.67 * 400 / 6.012)
    assert SINGAPORE_LIMITS == {}


def test_wet_bulb_matches_stulls_example():
    from simulation.comfort_metrics import wet_bulb_c

    assert float(wet_bulb_c(20, 50)) == pytest.approx(13.7, abs=0.05)


def test_globe_equals_air_when_surfaces_match_and_rises_with_radiation():
    from simulation.comfort_metrics import globe_c

    assert float(globe_c(25, 25, 0.5)) == pytest.approx(25, abs=1e-6)
    warm = float(globe_c(25, 35, 0.2))
    assert 25 < warm < 35
    # ISO 7726 relation holds at the solution
    ta, tr, tg = 298.15, 308.15, warm + 273.15
    assert tr**4 == pytest.approx(tg**4 + 2.5e8 * 0.2**0.6 * (tg - ta), rel=1e-9)


def test_wbgt_and_utci_for_a_hot_concourse():
    from simulation.comfort_metrics import utci_c, wbgt_indoor_c

    wbgt = float(wbgt_indoor_c(30, 30, 0.5, 60))
    assert 25 < wbgt < 27  # 0.7 x 24.1 + 0.3 x 30
    assert 29 < float(utci_c(30, 30, 0.5, 60)) < 33
