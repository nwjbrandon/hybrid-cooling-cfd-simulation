"""Local discomfort and the other comfort metrics the standards use (part 06).

- draught rate DR = (34 - t_a)(v - 0.05)^0.62 (0.37 v Tu + 3.14), categories
  A / B / C under 10 / 20 / 30 % [ISO 7730];
- head-to-ankle difference: PD = 100 / (1 + exp(5.76 - 0.856 dT)), dT under
  2 / 3 / 4 K [ISO 7730];
- floor temperature: PD = 100 - 94 exp(-1.387 + 0.118 t_f - 0.0025 t_f^2),
  19 to 29 °C [ISO 7730];
- operative temperature t_o = A t_a + (1 - A) t_r, A 0.5 / 0.6 / 0.7 by speed
  [ISO 7730];
- ADPI: the share with -1.7 < theta < 1.1 K and v < 0.35 m/s, at least 80 %
  [ASHRAE 113].

Draught rate holds for 20 to 26 °C and up to 0.5 m/s; elsewhere it isn't scored
(NaN), which also leaves out fan jets, where moving air is wanted. Singapore's
SS 553:2026 and SS 554:2026 limits aren't public: `SINGAPORE_LIMITS` stays
empty until the standards are bought (decision 14).
"""

import math

import numpy as np
from numpy.typing import ArrayLike, NDArray

DR_LIMITS_PCT = (10.0, 20.0, 30.0)
DELTA_T_LIMITS_K = (2.0, 3.0, 4.0)
FLOOR_RANGE_C = (19.0, 29.0)
ADPI_TARGET_PCT = 80.0
WARM_CEILING_LIMIT_K = 5.0
COOL_WALL_LIMIT_K = 10.0
SINGAPORE_LIMITS: dict[str, float] = {}
"""SS 553:2026 / SS 554:2026, once bought (decision 14): left empty, not guessed."""

# SolarCal, direct beam only [Arens15, ASHRAE 55 App. C]; values to verify.
SOLAR_PROJECTED_AREA_FACTOR = 0.25
"""A_p / A_D for a seated person, sun about 30 degrees up, facing it (to verify)."""
SOLAR_ABSORPTIVITY = 0.67
RADIANT_HEAT_TRANSFER_W_M2K = 6.012


def draught_rate(air_c: ArrayLike, speed: ArrayLike, k: ArrayLike) -> NDArray:
    """Return ISO 7730's draught rate in %, NaN outside 20 to 26 °C or above 0.5 m/s."""
    t = np.asarray(air_c, dtype=float)
    v = np.maximum(np.asarray(speed, dtype=float), 0.05)
    turbulence = 100 * np.sqrt(2 * np.maximum(np.asarray(k, dtype=float), 0) / 3) / v
    turbulence = np.minimum(turbulence, 60.0)
    dr = (34 - t) * (v - 0.05) ** 0.62 * (0.37 * v * turbulence + 3.14)
    valid = (t >= 20) & (t <= 26) & (np.asarray(speed) <= 0.5)
    return np.where(valid, np.minimum(dr, 100.0), np.nan)


def vertical_dissatisfied(delta_t: ArrayLike) -> NDArray:
    """Return the % dissatisfied by a head-to-ankle temperature difference."""
    return 100 / (1 + np.exp(5.76 - 0.856 * np.asarray(delta_t, dtype=float)))


def floor_dissatisfied(floor_c: ArrayLike) -> NDArray:
    """Return the % dissatisfied by a floor's surface temperature."""
    t = np.asarray(floor_c, dtype=float)
    return 100 - 94 * np.exp(-1.387 + 0.118 * t - 0.0025 * t**2)


def operative_c(air_c: ArrayLike, radiant_c: ArrayLike, speed: ArrayLike) -> NDArray:
    """Return the operative temperature, weighting air more as the air moves."""
    v = np.asarray(speed, dtype=float)
    weight = np.where(v < 0.2, 0.5, np.where(v < 0.6, 0.6, 0.7))
    return weight * np.asarray(air_c) + (1 - weight) * np.asarray(radiant_c)


def adpi_pct(air_c: ArrayLike, speed: ArrayLike, control_c: float) -> float:
    """Return ASHRAE 113's air diffusion performance index, in %."""
    t = np.asarray(air_c, dtype=float)
    v = np.asarray(speed, dtype=float)
    theta = (t - control_c) - 7.66 * (v - 0.15)
    good = (theta > -1.7) & (theta < 1.1) & (v < 0.35)
    return round(100 * float(good.mean()), 1) if t.size else 0.0


def solar_mrt_rise_k(beam_w_m2: float) -> float:
    """Return SolarCal's rise in mean radiant temperature for a person in the sun."""
    return (
        SOLAR_PROJECTED_AREA_FACTOR
        * SOLAR_ABSORPTIVITY
        * beam_w_m2
        / RADIANT_HEAT_TRANSFER_W_M2K
    )


def shares(values: NDArray, limits: tuple[float, ...]) -> dict[str, float]:
    """Return the share of points within each category limit, and out of range."""
    finite = np.isfinite(values)
    count = max(values.size, 1)
    result = {
        f"pct_{name}": round(100 * float((finite & (values < limit)).sum()) / count, 1)
        for name, limit in zip("abc", limits, strict=False)
    }
    result["pct_out_of_range"] = round(100 * float((~finite).sum()) / count, 1)
    return result


def sun_beam_w_m2(solar_w: float, glass_area_m2: float, altitude_deg: float) -> float:
    """Return the transmitted beam irradiance, normal to the sun, through glazing."""
    if glass_area_m2 <= 0:
        return 0.0
    return solar_w / (glass_area_m2 * math.cos(math.radians(altitude_deg)))
