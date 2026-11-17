"""Traffic-light checks on a run: per zone, device, opening and the run (part 09).

Each check is green, amber or red with the reason in words, the way commercial
tools give a per-rack "cooling check" or a go/no-go [IND]. Thresholds:

- occupied zone: green with the mean below 26 °C and >= 90 % of valid cells
  within ASHRAE PMV ±0.5; amber at 80-90 %; red below 80 % or above 26 °C;
- diffuser: green with draught under 20 % below it; amber at 20-30 %; red over
  30 % or dumping;
- fan: green within ASHRAE 55's speed limit where people sit; amber over
  0.8 m/s without occupant control; red where no comfort model is valid;
- opening: red when the heat it brings in exceeds the spare capacity;
- run: green converged with energy within 1 %; amber averaged (oscillating) or
  1-5 %; red not converged or over 5 %.

"Dumping" (a cold jet falling into the occupied zone) is our rule: over 10 %
of the occupied cells under a diffuser at least 2 K below the occupied mean
while moving faster than 0.3 m/s. Singapore's SS 553 limit replaces 26 °C once
the standard is bought (decision 14).
"""

from dataclasses import asdict, dataclass
from typing import Literal

from simulation.constants import TARGET_ROOM_C

Status = Literal["green", "amber", "red"]
PMV_GREEN_PCT, PMV_AMBER_PCT = 90.0, 80.0
DR_GREEN_PCT, DR_RED_PCT = 20.0, 30.0
STILL_AIR_LIMIT_M_S = 0.8
"""ASHRAE 55's limit without occupant control of the air speed."""
ENERGY_GREEN_PCT, ENERGY_RED_PCT = 1.0, 5.0
RANK = {"green": 0, "amber": 1, "red": 2}


@dataclass(frozen=True)
class Check:
    """One traffic light: what it is about, its colour and why."""

    kind: Literal["zone", "diffuser", "fan", "opening", "cabin", "run"]
    name: str
    status: Status
    reason: str

    def as_dict(self) -> dict:
        """Return the check as plain data for the summary."""
        return asdict(self)


def run_checks(summary: dict) -> list[Check]:
    """Return every check a run's summary supports, worst first within each kind."""
    checks = [_zone(summary)]
    devices = summary.get("devices") or {}
    checks += [_diffuser(d) for d in devices.get("supplies", [])]
    fans_controlled = (summary.get("comfort") or {}).get("fans_controlled", True)
    checks += [_fan(f, fans_controlled) for f in devices.get("fans", [])]
    spare = (summary.get("estimate") or {}).get("spare_w")
    checks += [_opening(o, spare) for o in summary.get("openings", [])]
    if summary.get("cabin", {}).get("seats"):
        checks += _cabin(summary["cabin"]["seats"])
    checks.append(_run(summary))
    return checks


CABIN_TARGET_C = (18.3, 23.9)
CABIN_MAX_C = 26.7
CABIN_VERTICAL_K = 2.8
CABIN_SPEED_M_S = 0.36
"""ASHRAE 161-2023's cabin limits, as quoted by [NASEM26] (part 14): the target
operative range, the in-flight maximum, head to ankle within a seat, and the
seated air speed."""


def _cabin(seats: list[dict]) -> list[Check]:
    """Return the cabin checks over every seat."""
    operative = [s["operative_c"] for s in seats]
    low, high = min(operative), max(operative)
    if CABIN_TARGET_C[0] <= low and high <= CABIN_TARGET_C[1]:
        status: Status = "green"
    elif high <= CABIN_MAX_C:
        status = "amber"
    else:
        status = "red"
    range_text = f"seats {low:.1f} to {high:.1f} °C operative"
    checks = [
        Check(
            "cabin",
            "Cabin temperature",
            status,
            f"{range_text}; target {CABIN_TARGET_C[0]:g}-{CABIN_TARGET_C[1]:g} °C, "
            f"at most {CABIN_MAX_C:g} °C in flight (ASHRAE 161)",
        )
    ]
    steep = [s for s in seats if s["head_ankle_k"] > CABIN_VERTICAL_K]
    worst = max(s["head_ankle_k"] for s in seats)
    checks.append(
        Check(
            "cabin",
            "Head to ankle",
            "red" if steep else "green",
            f"{len(steep)} of {len(seats)} seats over {CABIN_VERTICAL_K:g} K "
            f"(largest {worst:.1f} K)",
        )
    )
    fast = [s for s in seats if s["speed_max_m_s"] > CABIN_SPEED_M_S]
    checks.append(
        Check(
            "cabin",
            "Air speed at the head",
            "amber" if fast else "green",
            f"{len(fast)} of {len(seats)} seats over {CABIN_SPEED_M_S:g} m/s seated",
        )
    )
    return checks


def overall(checks: list[Check]) -> Status:
    """Return the worst colour among the checks."""
    return max((c.status for c in checks), key=RANK.__getitem__, default="green")


def _zone(summary: dict) -> Check:
    occupied = summary["occupied"]
    mean = occupied["air_c"]["mean"]
    ashrae = occupied.get("pmv_ashrae") or {}
    within = ashrae.get("pct_within_0_5", occupied.get("pct_pmv_adjusted_within_0_5"))
    out = ashrae.get("pct_out_of_range", 0.0)
    valid = 100.0 - out
    share = 100.0 * within / valid if valid > 0 else 0.0
    words = (
        f"mean {mean:.1f} °C; {share:.0f} % of valid cells within ASHRAE PMV ±0.5"
        + (f" ({out:.0f} % out of the model's range)" if out else "")
    )
    if mean > TARGET_ROOM_C:
        return Check(
            "zone", "Occupied zone", "red", f"above {TARGET_ROOM_C:g} °C: {words}"
        )
    if share >= PMV_GREEN_PCT:
        return Check("zone", "Occupied zone", "green", words)
    status: Status = "amber" if share >= PMV_AMBER_PCT else "red"
    return Check("zone", "Occupied zone", status, words)


def _diffuser(device: dict) -> Check:
    name = device["name"]
    if device.get("dumping"):
        return Check(
            "diffuser",
            name,
            "red",
            f"dumping: {device['dumping_pct']:.0f} % of the cells under it are 2 K "
            "colder than the room and moving",
        )
    draught = device.get("draught_max_pct")
    if draught is None:
        return Check("diffuser", name, "green", "no draught scored under it")
    words = f"draught up to {draught:.0f} % under it"
    if draught < DR_GREEN_PCT:
        return Check("diffuser", name, "green", words)
    status: Status = "amber" if draught <= DR_RED_PCT else "red"
    return Check("diffuser", name, status, words)


def _fan(device: dict, controlled: bool) -> Check:
    name = device["name"]
    speed = device["speed_max_m_s"]
    if device.get("pct_out_of_range", 0.0) >= 100.0:
        return Check("fan", name, "red", "no comfort model is valid where people sit")
    words = (
        f"up to {speed:.2f} m/s where people sit; "
        f"{device['pct_within_0_5']:.0f} % within ASHRAE PMV ±0.5"
    )
    if not controlled and speed > STILL_AIR_LIMIT_M_S:
        return Check(
            "fan",
            name,
            "amber",
            f"{words}; over {STILL_AIR_LIMIT_M_S} m/s without occupant control",
        )
    return Check("fan", name, "green", words)


def _opening(opening: dict, spare_w: float | None) -> Check:
    gain = -opening["heat_w"]
    words = f"brings in {gain / 1000:.1f} kW"
    if spare_w is not None and gain > max(spare_w, 0.0):
        return Check(
            "opening",
            opening["name"],
            "red",
            f"{words}, more than the {max(spare_w, 0) / 1000:.1f} kW spare capacity",
        )
    return Check("opening", opening["name"], "green", words)


def _run(summary: dict) -> Check:
    energy = abs(summary["energy"]["error_pct"])
    convergence = summary.get("convergence") or {}
    capped = convergence.get("speed_limited_cells", 0)
    if capped:
        return Check(
            "run",
            "Run quality",
            "red",
            f"the 30 m/s speed limit still caps {capped} cells at the end: the flow "
            "there isn't a solution",
        )
    if not summary.get("settled", False) or energy > ENERGY_RED_PCT:
        return Check(
            "run",
            "Run quality",
            "red",
            f"not converged; energy balance {summary['energy']['error_pct']:+.1f} %",
        )
    if convergence.get("averaged") or energy > ENERGY_GREEN_PCT:
        how = (
            "averaged over an oscillation" if convergence.get("averaged") else "settled"
        )
        return Check(
            "run",
            "Run quality",
            "amber",
            f"{how}; energy balance {summary['energy']['error_pct']:+.1f} %",
        )
    return Check(
        "run",
        "Run quality",
        "green",
        f"converged; energy balance {summary['energy']['error_pct']:+.1f} %",
    )
