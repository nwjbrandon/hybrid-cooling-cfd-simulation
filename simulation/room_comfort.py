"""Score thermal comfort: PMV by ISO 7730, and by ASHRAE 55-2023 with air speed.

- **PMV (ISO 7730)** scores each point at its relative air speed. ISO 7730 has
  no cooling-effect method, and its model holds for 10 to 30 °C air, 10 to 40 °C
  radiant, 0 to 1 m/s and PMV within ±2.
- **PMV (ASHRAE 55-2023, elevated air speed)** subtracts the cooling effect of
  air above 0.1 m/s from the air and radiant temperatures, then scores at
  0.1 m/s where the cooling effect is positive and at the local speed
  elsewhere: the rule `pythermalcomfort.models.pmv_ppd_ashrae` applies (the
  tests use it as the oracle). It holds for 10 to 40 °C and up to 2 m/s with
  occupant control of the fans (0.8 m/s without).

Points outside a model's range are flagged rather than scored as comfortable
or not; summaries report them as an out-of-range share.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pythermalcomfort.environment import v_relative
from pythermalcomfort.models import pmv_ppd_iso

from simulation.comfort_table import cooling_effect
from simulation.constants import STILL_AIR_M_S

ISO_AIR_C = (10.0, 30.0)
ISO_RADIANT_C = (10.0, 40.0)
ISO_SPEED_M_S = 1.0
ISO_PMV = 2.0
ASHRAE_AIR_C = (10.0, 40.0)
ASHRAE_RADIANT_C = (10.0, 40.0)
ASHRAE_SPEED_M_S = 2.0
ASHRAE_SPEED_NO_CONTROL_M_S = 0.8


@dataclass(frozen=True)
class ComfortResult:
    """PMV and PPD by both methods, where each is valid, and the cooling effect."""

    pmv: NDArray[np.float64]
    ppd: NDArray[np.float64]
    pmv_adjusted: NDArray[np.float64]
    ppd_adjusted: NDArray[np.float64]
    iso_valid: NDArray[np.bool_]
    ashrae_valid: NDArray[np.bool_]
    cooling_effect: NDArray[np.float64]
    ce_filled: NDArray[np.bool_]


def room_comfort(
    air_c: ArrayLike,
    radiant_c: ArrayLike,
    speed_m_s: ArrayLike,
    rh_pct: ArrayLike,
    met: float,
    clo: float,
    fans_controlled: bool = True,
    ce_method: str = "auto",
) -> ComfortResult:
    """Return PMV and PPD at each point by ISO 7730 and ASHRAE 55-2023.

    `speed_m_s` is the air speed; the speed relative to a moving body is used,
    as both standards do. `fans_controlled` says whether occupants can adjust
    the fans (it sets ASHRAE's speed limit).
    """
    air = np.asarray(air_c, dtype=float)
    radiant = np.broadcast_to(np.asarray(radiant_c, dtype=float), air.shape)
    speed = np.broadcast_to(np.asarray(speed_m_s, dtype=float), air.shape)
    relative = np.asarray(v_relative(speed, met), dtype=float)
    rh = np.broadcast_to(np.asarray(rh_pct, dtype=float), air.shape)
    plain = _pmv(air, radiant, relative, rh, met, clo)
    # The cooling effect is tabulated at one humidity: the mean of the local RH.
    mean_rh = float(rh.mean()) if rh.size else float(np.asarray(rh_pct).mean())
    effect = cooling_effect(air, radiant, relative, mean_rh, met, clo, ce_method)
    scored_speed = np.where(effect.ce > 0, STILL_AIR_M_S, relative)
    adjusted = _pmv(air - effect.ce, radiant - effect.ce, scored_speed, rh, met, clo)
    limit = ASHRAE_SPEED_M_S if fans_controlled else ASHRAE_SPEED_NO_CONTROL_M_S
    iso_valid = (
        _within(air, ISO_AIR_C)
        & _within(radiant, ISO_RADIANT_C)
        & (relative <= ISO_SPEED_M_S)
        & (np.abs(plain[0]) <= ISO_PMV)
    )
    ashrae_valid = (
        _within(air, ASHRAE_AIR_C)
        & _within(radiant, ASHRAE_RADIANT_C)
        & (relative <= limit)
    )
    return ComfortResult(
        pmv=plain[0],
        ppd=plain[1],
        pmv_adjusted=adjusted[0],
        ppd_adjusted=adjusted[1],
        iso_valid=iso_valid,
        ashrae_valid=ashrae_valid,
        cooling_effect=effect.ce,
        ce_filled=effect.filled,
    )


def _pmv(air, radiant, speed, rh_pct, met, clo) -> tuple[NDArray, NDArray]:
    result = pmv_ppd_iso(
        tdb=air,
        tr=radiant,
        vr=speed,
        rh=rh_pct,
        met=met,
        clo=clo,
        limit_inputs=False,
        round_output=False,
    )
    return np.asarray(result.pmv, dtype=float), np.asarray(result.ppd, dtype=float)


def _within(values: NDArray[np.float64], bounds: tuple[float, float]) -> NDArray:
    return (values >= bounds[0]) & (values <= bounds[1])
