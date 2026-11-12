"""Score thermal comfort as PMV and PPD, with the ASHRAE 55 air-speed adjustment."""

import warnings
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from pythermalcomfort.environment import v_relative
from pythermalcomfort.models import cooling_effect, pmv_ppd_iso

from simulation.constants import STILL_AIR_M_S


@dataclass(frozen=True)
class ComfortResult:
    """PMV and PPD, plain and adjusted for air speed."""

    pmv: NDArray[np.float64]
    ppd: NDArray[np.float64]
    pmv_adjusted: NDArray[np.float64]
    ppd_adjusted: NDArray[np.float64]


def room_comfort(
    air_c: ArrayLike,
    radiant_c: ArrayLike,
    speed_m_s: ArrayLike,
    rh_pct: float,
    met: float,
    clo: float,
) -> ComfortResult:
    """Return PMV and PPD at each point.

    Plain PMV is ISO 7730 at the local air speed, as most CFD reports use it.
    Adjusted PMV follows ASHRAE 55 above 0.1 m/s: it subtracts the cooling effect
    of the moving air from the air and radiant temperatures, then scores at still
    air. Inputs outside ISO 7730's range are scored anyway rather than dropped.
    """
    air = np.asarray(air_c, dtype=float)
    radiant = np.broadcast_to(np.asarray(radiant_c, dtype=float), air.shape)
    speed = np.broadcast_to(np.asarray(speed_m_s, dtype=float), air.shape)
    relative = np.asarray(v_relative(speed, met), dtype=float)
    plain = pmv_ppd_iso(
        tdb=air,
        tr=radiant,
        vr=relative,
        rh=rh_pct,
        met=met,
        clo=clo,
        limit_inputs=False,
        round_output=False,
    )
    effect = np.zeros_like(air)
    moving = relative > STILL_AIR_M_S
    if moving.any():
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = cooling_effect(
                tdb=air[moving],
                tr=radiant[moving],
                vr=relative[moving],
                rh=rh_pct,
                met=met,
                clo=clo,
            )
        effect[moving] = np.asarray(result.ce, dtype=float)
    adjusted = pmv_ppd_iso(
        tdb=air - effect,
        tr=radiant - effect,
        vr=np.full_like(air, STILL_AIR_M_S),
        rh=rh_pct,
        met=met,
        clo=clo,
        limit_inputs=False,
        round_output=False,
    )
    return ComfortResult(
        pmv=np.asarray(plain.pmv, dtype=float),
        ppd=np.asarray(plain.ppd, dtype=float),
        pmv_adjusted=np.asarray(adjusted.pmv, dtype=float),
        ppd_adjusted=np.asarray(adjusted.ppd, dtype=float),
    )
