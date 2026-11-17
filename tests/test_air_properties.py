import pytest

from simulation.air_properties import (
    SEA_LEVEL,
    air_at,
    density_kg_m3,
    dynamic_viscosity_pa_s,
    kg_min_to_l_s,
)


def test_cabin_air_at_cruise():
    """Part 14: about 0.89 kg/m³ at 75 kPa and 22 °C."""
    assert density_kg_m3(75, 22) == pytest.approx(0.885, abs=0.01)
    air = air_at(75, 22)
    assert air.nu_m2_s == pytest.approx(2.0e-5, rel=0.06)
    assert air.beta_1_k == pytest.approx(1 / 295.15)
    # The same watts warm cabin air about 35 % more than the sea-level constants.
    assert SEA_LEVEL.rho_cp / air.rho_cp == pytest.approx(1.35, abs=0.02)


def test_outside_air_per_person_by_mass():
    """CS-25's 0.25 kg/min: about 4.7 L/s at altitude and 3.4 L/s at sea level."""
    assert kg_min_to_l_s(0.25, air_at(75, 22)) == pytest.approx(4.7, abs=0.05)
    assert kg_min_to_l_s(0.25, SEA_LEVEL) == pytest.approx(3.47, abs=0.05)


def test_buildings_keep_the_sea_level_constants():
    assert air_at(None, 30) is SEA_LEVEL
    assert dynamic_viscosity_pa_s(20) == pytest.approx(1.81e-5, rel=0.01)
