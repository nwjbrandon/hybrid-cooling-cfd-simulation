"""Decide when a steady run has settled, from its outlet temperature history.

Buoyant room flows rarely meet SIMPLE's residual targets: the plume wobbles a
little forever. A run counts as settled once the outlet temperature stays in a
narrow band and the heat the supply air removes matches the heat put in.
"""

import numpy as np
from numpy.typing import NDArray

from simulation.constants import AIR_CP_J_KG_K, AIR_DENSITY_KG_M3
from simulation.loads import SupplyLoad

KELVIN = 273.15
MIN_ITERATIONS = 1500
WINDOW_ITERATIONS = 400
BAND_K = 0.5
ENERGY_TOLERANCE_PCT = 3.0


def exhaust_c(history: NDArray[np.float64], window: int = WINDOW_ITERATIONS) -> float:
    """Return the outlet temperature averaged over the last `window` iterations."""
    if not len(history):
        raise ValueError("No outlet temperatures recorded")
    recent = history[history[:, 0] > history[-1, 0] - window]
    return float(recent[:, 1].mean()) - KELVIN


def heat_removed_w(exhaust: float, supplies: list[SupplyLoad]) -> float:
    """Return the heat the supply air carries out as it warms to the exhaust."""
    return sum(
        AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K * s.flow_m3_s * (exhaust - s.temperature_c)
        for s in supplies
    )


def energy_error_pct(
    exhaust: float, supplies: list[SupplyLoad], added_w: float
) -> float:
    """Return how far the heat removed is from the heat added, as a percentage."""
    removed = heat_removed_w(exhaust, supplies)
    return 100 * (removed - added_w) / added_w if added_w else 0.0


def is_settled(
    history: NDArray[np.float64], supplies: list[SupplyLoad], added_w: float
) -> bool:
    """Return whether the outlet temperature is steady and the heat balances."""
    if not len(history) or history[-1, 0] < MIN_ITERATIONS:
        return False
    recent = history[history[:, 0] > history[-1, 0] - WINDOW_ITERATIONS, 1]
    if np.ptp(recent) > BAND_K:
        return False
    error = energy_error_pct(exhaust_c(history), supplies, added_w)
    return abs(error) <= ENERGY_TOLERANCE_PCT
