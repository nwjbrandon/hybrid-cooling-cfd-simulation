"""Air at the pressure and temperature it's at: buildings and aircraft cabins (part 14).

A cabin at cruise is pressurised to at most 2,440 m (8,000 ft), about 75 kPa
[NRC02]: at 22 °C its air is about 0.89 kg/m³, not 1.2, so the same watts warm
it about 35 % more and the same mass of outside air takes more volume. Density
follows the ideal gas law; viscosity Sutherland's law; the expansion
coefficient of an ideal gas is 1/T. A building keeps the sea-level constants of
`simulation/constants.py` (1.2 kg/m³, the design values the rest of the tool was
checked with); only a scenario with `cabin_pressure_kpa` set changes them.
"""

from dataclasses import dataclass

from simulation.constants import (
    AIR_CP_J_KG_K,
    AIR_DENSITY_KG_M3,
    AIR_EXPANSION_1_K,
    AIR_KINEMATIC_VISCOSITY_M2_S,
)

GAS_CONSTANT_J_KG_K = 287.05
KELVIN = 273.15
SEA_LEVEL_KPA = 101.325
SUTHERLAND_MU0 = 1.716e-5
SUTHERLAND_T0 = 273.15
SUTHERLAND_S = 110.4


@dataclass(frozen=True)
class AirProperties:
    """Density, heat capacity, kinematic viscosity and expansion of the air."""

    density_kg_m3: float = AIR_DENSITY_KG_M3
    cp_j_kg_k: float = AIR_CP_J_KG_K
    nu_m2_s: float = AIR_KINEMATIC_VISCOSITY_M2_S
    beta_1_k: float = AIR_EXPANSION_1_K

    @property
    def rho_cp(self) -> float:
        """Return the volumetric heat capacity, J/m³K."""
        return self.density_kg_m3 * self.cp_j_kg_k


SEA_LEVEL = AirProperties()


def density_kg_m3(pressure_kpa: float, temperature_c: float) -> float:
    """Return the density of dry air by the ideal gas law."""
    return pressure_kpa * 1000 / (GAS_CONSTANT_J_KG_K * (temperature_c + KELVIN))


def dynamic_viscosity_pa_s(temperature_c: float) -> float:
    """Return air's dynamic viscosity by Sutherland's law."""
    t = temperature_c + KELVIN
    return (
        SUTHERLAND_MU0
        * (t / SUTHERLAND_T0) ** 1.5
        * (SUTHERLAND_T0 + SUTHERLAND_S)
        / (t + SUTHERLAND_S)
    )


def air_at(pressure_kpa: float | None, temperature_c: float) -> AirProperties:
    """Return the air's properties: sea-level constants without a cabin pressure."""
    if pressure_kpa is None:
        return SEA_LEVEL
    rho = density_kg_m3(pressure_kpa, temperature_c)
    return AirProperties(
        density_kg_m3=rho,
        cp_j_kg_k=AIR_CP_J_KG_K,
        nu_m2_s=dynamic_viscosity_pa_s(temperature_c) / rho,
        beta_1_k=1 / (temperature_c + KELVIN),
    )


def kg_min_to_l_s(kg_per_min: float, air: AirProperties) -> float:
    """Return a mass flow per minute as litres a second of air at that density."""
    return kg_per_min / 60 / air.density_kg_m3 * 1000
