"""Decide when a steady run has converged, or should be averaged instead.

Criteria [ChenSrebric02, Celik08], checked as the solver runs:

1. at least 1,500 iterations, and 300 after the heat sources finish ramping;
2. mass: supply and return flows within 0.1 %;
3. energy: heat removed by the supply air within 1 % of the heat added;
4. monitors steady: over the last 200 iterations the outlet temperature and
   the occupied-zone point monitors move by under 0.05 K, and their speeds by
   under 2 % (or 0.01 m/s, for nearly still air).

Buoyant rooms often never meet 4: plumes wobble with no trend. When the
monitors oscillate without drifting, the run averages the fields over 1,500
more iterations instead [Ramponi12, Blocken15] and reports the oscillation
amplitude (half the peak-to-peak swing). Above 0.3 K or 20 % of the local
speed it is flagged as unsteady: a
transient run would describe it better. Those two thresholds, and the 0.01 m/s
floor, are our judgement, not published values.
"""

from dataclasses import asdict, dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.air_properties import SEA_LEVEL
from simulation.loads import SupplyLoad

KELVIN = 273.15
MIN_ITERATIONS = 1500
RAMP_ITERATIONS = 300
WINDOW_ITERATIONS = 200
TREND_WINDOW_ITERATIONS = 1000
MASS_ROWS = 20
TREND_FLOOR_K = 0.1
MASS_TOLERANCE_PCT = 0.1
ENERGY_TOLERANCE_PCT = 1.0
MONITOR_BAND_K = 0.05
MONITOR_BAND_SPEED = 0.02
MONITOR_SPEED_FLOOR_M_S = 0.01
UNSTEADY_K = 0.3
UNSTEADY_SPEED = 0.2
AVERAGE_AFTER_ITERATIONS = 2000
"""Earliest iteration at which an oscillating run switches to averaging."""

# Kept for format-1 history files and the page's text about them.
BAND_K = 0.5
WINDOW_ITERATIONS_V1 = 400


@dataclass(frozen=True)
class Monitors:
    """Occupied-zone point monitors: iterations, temperature (K) and speed per point."""

    iterations: NDArray[np.float64]
    temperature_k: NDArray[np.float64]
    speed_m_s: NDArray[np.float64]

    @classmethod
    def empty(cls) -> Monitors:
        """Return monitors with no rows yet."""
        return cls(np.zeros(0), np.zeros((0, 0)), np.zeros((0, 0)))


@dataclass(frozen=True)
class Convergence:
    """Where a run stands against each criterion, and what to do next."""

    iteration: int
    mass_pct: float | None
    energy_pct: float | None
    monitors_steady: bool
    oscillation_k: float
    oscillation_pct: float
    trending: bool
    decision: str
    """`continue`, `settled`, or `average` (start averaging now)."""

    @property
    def unsteady(self) -> bool:
        """Return whether the swing is too big for a steady answer."""
        return (
            self.oscillation_k > UNSTEADY_K
            or self.oscillation_pct > 100 * UNSTEADY_SPEED
        )

    def as_dict(self) -> dict:
        """Return the criteria for `summary.json`."""
        values = asdict(self)
        values["unsteady"] = self.unsteady
        return {
            k: round(v, 4) if isinstance(v, float) else v
            for k, v in values.items()
            if k != "decision"
        }


def exhaust_c(history: NDArray[np.float64], window: int = WINDOW_ITERATIONS) -> float:
    """Return the outlet temperature averaged over the last `window` iterations."""
    if not len(history):
        raise ValueError("No outlet temperatures recorded")
    recent = history[history[:, 0] > history[-1, 0] - window]
    return float(recent[:, 1].mean()) - KELVIN


def heat_removed_w(
    exhaust: float, supplies: list[SupplyLoad], rho_cp: float = SEA_LEVEL.rho_cp
) -> float:
    """Return the heat the supply air carries out as it warms to the exhaust."""
    return sum(rho_cp * s.flow_m3_s * (exhaust - s.temperature_c) for s in supplies)


def energy_error_pct(
    exhaust: float,
    supplies: list[SupplyLoad],
    added_w: float,
    opening_w: float = 0.0,
    rho_cp: float = SEA_LEVEL.rho_cp,
) -> float:
    """Return how far the heat removed is from the heat added, as a percentage.

    `opening_w` is the heat carried out through doors and open sides.
    """
    removed = heat_removed_w(exhaust, supplies, rho_cp) + opening_w
    return 100 * (removed - added_w) / added_w if added_w else 0.0


def mass_error_pct(
    supply: NDArray[np.float64], returns: NDArray[np.float64]
) -> float | None:
    """Return the latest mismatch of return against supply flow, as a percentage.

    `supply` and `returns` are (iteration, summed phi) rows; supply phi is
    negative (into the room), return phi positive.
    """
    if not len(supply) or not len(returns):
        return None
    inflow = -float(supply[-MASS_ROWS:, 1].mean())
    outflow = float(returns[-MASS_ROWS:, 1].mean())
    return 100 * (outflow - inflow) / inflow if inflow else None


def assess(
    history: NDArray[np.float64],
    monitors: Monitors,
    supply_flow: NDArray[np.float64],
    return_flow: NDArray[np.float64],
    supplies: list[SupplyLoad],
    added_w: float,
    energy_window: int = WINDOW_ITERATIONS,
    opening_w: float = 0.0,
    rho_cp: float = SEA_LEVEL.rho_cp,
) -> Convergence:
    """Return the run's convergence and whether to stop, average or carry on.

    `energy_window` is how many iterations the exhaust temperature is averaged
    over for the energy check: the averaging window for an averaged run.
    """
    if not len(history):
        return Convergence(0, None, None, False, 0.0, 0.0, False, "continue")
    iteration = int(history[-1, 0])
    energy = energy_error_pct(
        exhaust_c(history, energy_window), supplies, added_w, opening_w, rho_cp
    )
    mass = mass_error_pct(supply_flow, return_flow)
    swing_k, swing_pct, steady = _monitor_swing(history, monitors, WINDOW_ITERATIONS)
    trending = _trending(history, monitors)
    enough = iteration >= max(MIN_ITERATIONS, RAMP_ITERATIONS + 300)
    balanced = abs(energy) <= ENERGY_TOLERANCE_PCT and (
        mass is None or abs(mass) <= MASS_TOLERANCE_PCT
    )
    decision = "continue"
    if enough and balanced and steady:
        decision = "settled"
    elif iteration >= AVERAGE_AFTER_ITERATIONS and not steady and not trending:
        decision = "average"
    return Convergence(
        iteration, mass, energy, steady, swing_k, swing_pct, trending, decision
    )


def _window(iterations: NDArray[np.float64], last: float, size: int) -> NDArray:
    return iterations > last - size


def _monitor_swing(
    history: NDArray[np.float64], monitors: Monitors, size: int
) -> tuple[float, float, bool]:
    """Return the largest amplitude in K and in % of speed, and whether both are small.

    Amplitude is half the peak-to-peak swing over the window; steady means the
    whole swing is under 0.05 K and 2 % of speed (or 0.01 m/s).
    """
    last = history[-1, 0]
    outlet = history[_window(history[:, 0], last, size), 1]
    swing_k = float(np.ptp(outlet)) if len(outlet) else 0.0
    swing_pct = 0.0
    steady_speed = True
    if len(monitors.iterations):
        recent = _window(monitors.iterations, monitors.iterations[-1], size)
        if recent.sum() >= 2:
            temps = monitors.temperature_k[recent]
            speeds = monitors.speed_m_s[recent]
            swing_k = max(swing_k, float(np.ptp(temps, axis=0).max()))
            spread = np.ptp(speeds, axis=0)
            scale = np.maximum(speeds.mean(axis=0), 1e-6)
            swing_pct = float(100 * (spread / scale).max())
            allowed = np.maximum(MONITOR_BAND_SPEED * scale, MONITOR_SPEED_FLOOR_M_S)
            steady_speed = bool((spread <= allowed).all())
    steady = swing_k <= MONITOR_BAND_K and steady_speed
    return swing_k / 2, swing_pct / 2, steady


def _trending(history: NDArray[np.float64], monitors: Monitors) -> bool:
    """Return whether the room is still warming or cooling rather than wobbling.

    Looks at the outlet and the mean of the point monitors (single points wander
    slowly in plumes, which is oscillation, not drift). Drifting: over the last
    1,000 iterations, the means of the two halves differ by more than a quarter
    of the swing and more than 0.1 K.
    """
    last = history[-1, 0]
    series = [(history[:, 0], history[:, 1])]
    if len(monitors.iterations):
        series.append((monitors.iterations, monitors.temperature_k.mean(axis=1)))
    for iterations, values in series:
        recent = _window(iterations, last, TREND_WINDOW_ITERATIONS)
        span = iterations[recent]
        if recent.sum() < 20 or span[0] > last - 0.9 * TREND_WINDOW_ITERATIONS:
            return True
        y = values[recent]
        half = len(y) // 2
        shift = abs(y[half:].mean() - y[:half].mean())
        if shift > max(0.25 * np.ptp(y), TREND_FLOOR_K):
            return True
    return False


def envelope_gain_history(case_dir, envelope) -> NDArray[np.float64]:
    """Return (iteration, W) of the heat through the walls and glazing.

    Each envelope zone gains U A (T_out - T_air), with T_air the zone's mean
    air temperature as the solver reports it every 10 iterations.
    """
    from simulation.case.read_fields import read_volume_history

    total: dict[float, float] = {}
    counts: dict[float, int] = {}
    for zone in envelope:
        rows = read_volume_history(case_dir, f"air_{zone.name}")
        for iteration, kelvin in rows:
            gain = zone.ua_w_k * (zone.outdoor_c - (kelvin - KELVIN))
            total[iteration] = total.get(iteration, 0.0) + gain
            counts[iteration] = counts.get(iteration, 0) + 1
    complete = sorted(i for i in total if counts[i] == len(envelope))
    return np.array([(i, total[i]) for i in complete], dtype=float).reshape(-1, 2)


def heat_added_w(
    fixed_w: float, envelope_rows: NDArray[np.float64], window: int = WINDOW_ITERATIONS
) -> float:
    """Return the heat put in: fixed sources plus the recent mean envelope gain."""
    if not len(envelope_rows):
        return fixed_w
    recent = envelope_rows[envelope_rows[:, 0] > envelope_rows[-1, 0] - window]
    return fixed_w + float(recent[:, 1].mean())


def opening_flows(
    case_dir,
    openings: list,
    exhaust: float,
    window: int = WINDOW_ITERATIONS,
    rho_cp: float = SEA_LEVEL.rho_cp,
) -> list[dict]:
    """Return each opening's flows and the heat it carries out, averaged recently.

    The exchange is half the summed |flux| (in and out); the heat out is
    rho cp (sum phi T - T_exhaust sum phi): with the returns balancing the
    supply, that closes the energy check exactly.
    """
    from simulation.case.read_fields import read_surface_history

    flows = []
    for shape in openings:
        rows = {
            op: read_surface_history(case_dir, f"opening_{shape.index}_{op}")
            for op in ("sum", "sumMag", "weightedSum")
        }
        if any(not len(r) for r in rows.values()):
            continue
        mean = {
            op: float(r[r[:, 0] > r[-1, 0] - window, 1].mean())
            for op, r in rows.items()
        }
        # O2: the exchange is measured on the door plane, not the buffer's far
        # sides, where air also circulates without passing the door.
        door = {
            op: read_surface_history(case_dir, f"door_{shape.index}_{op}")
            for op in ("sum", "sumMag")
        }
        if all(len(r) for r in door.values()):
            for op, r in door.items():
                mean[f"door_{op}"] = float(r[r[:, 0] > r[-1, 0] - window, 1].mean())
        heat = rho_cp * (mean["weightedSum"] - (exhaust + KELVIN) * mean["sum"])
        flows.append(
            {
                "name": shape.opening.name,
                "model": shape.opening.resolved_model(),
                "exchange_m3_s": round(mean.get("door_sumMag", mean["sumMag"]) / 2, 5),
                "net_m3_s": round(mean.get("door_sum", mean["sum"]), 5),
                "heat_w": round(heat, 1),
            }
        )
    return flows
