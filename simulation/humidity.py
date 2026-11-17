"""Moist-air relations for local relative humidity (part 05, C25)."""

import numpy as np
from numpy.typing import ArrayLike, NDArray

ATMOSPHERE_PA = 101_325.0


def saturation_pa(air_c: ArrayLike) -> NDArray[np.float64]:
    """Return saturation vapour pressure over water (Magnus form, Alduchov 1996)."""
    t = np.asarray(air_c, dtype=float)
    return 610.94 * np.exp(17.625 * t / (t + 243.04))


def humidity_ratio(air_c: ArrayLike, rh_pct: ArrayLike) -> NDArray[np.float64]:
    """Return kg of water per kg of dry air."""
    vapour = np.asarray(rh_pct, dtype=float) / 100 * saturation_pa(air_c)
    return 0.622 * vapour / (ATMOSPHERE_PA - vapour)


def relative_humidity(air_c: ArrayLike, ratio: ArrayLike) -> NDArray[np.float64]:
    """Return RH (%) from temperature and humidity ratio, capped at 100."""
    w = np.asarray(ratio, dtype=float)
    vapour = w * ATMOSPHERE_PA / (0.622 + w)
    return np.clip(100 * vapour / saturation_pa(air_c), 0, 100)


def local_rh(
    air_c: NDArray[np.float64],
    moisture_g_kg: NDArray[np.float64],
    design_rh_pct: float,
    reference: NDArray[np.bool_],
) -> NDArray[np.float64]:
    """Return local RH so that the mean over `reference` cells is the design RH.

    Moisture is solved as g/kg above the supply; the design RH fixes the mean
    humidity ratio of the reference (occupied) cells, and each cell differs from
    it by its own excess moisture.
    """
    mean_ratio = float(humidity_ratio(air_c[reference].mean(), design_rh_pct))
    excess = (moisture_g_kg - moisture_g_kg[reference].mean()) / 1000
    return relative_humidity(air_c, mean_ratio + excess)
