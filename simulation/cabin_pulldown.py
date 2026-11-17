"""Cool a heat-soaked cabin at the gate: a lumped model and PCA sizing (part 14, C94).

One row of the cabin as nine nodes, after Zaparoli and de Andrade [Zaparoli03]:
cabin air (1), seat (2), upper fuselage wall (3), floor (4), under-floor air
(5), lower fuselage wall (6), outside air (7), and the two wall joints (8, 9),
which take the conductance-weighted mean of the walls around them. Supply air
enters the cabin at `supply_c` and leaves into the under-floor space; sun
falls on the crown (on the projected area, beta = 2/pi of the wall's) and
through windows onto the seat. The seat node stands for each of the row's
seats: the air and floor exchange heat with all of them. Masses, heat
capacities, U-values and areas are the paper's (Tables 2 and 3).

Two inputs the paper doesn't print, assumed here: the upper wall's solar
absorptivity (1.0), and the flow, the paper's stated minimum of 10 L/s
(0.012 kg/s) for each of the row's 4 passengers, 0.048 kg/s. With them the
paper's cool-down (50 °C soak, crown 60 °C, 40 °C outside, 1,200 W/m² sun,
15 °C supply) brings the cabin air below 25 °C a little before 2,000 s, as the
paper reports; the floor, the heaviest node, is still cooling at 4,000 s.

`pca_needed` finds the supply temperature that brings the cabin to a target
within a time (the certification-style 30 minutes from a soak above 46 °C
[NASEM26, Zaparoli03]); `snapshots` gives the cabin air and the heat the
surfaces still give off at chosen times, for steady CFD at those moments.
"""

import argparse
import json
import math
from dataclasses import asdict, dataclass, field

import numpy as np
from scipy.integrate import solve_ivp

BETA = 2 / math.pi
NODES = ("air", "seat", "upper_wall", "floor", "underfloor_air", "lower_wall")


@dataclass(frozen=True)
class CabinRow:
    """One cabin row's lumped properties (Zaparoli and de Andrade, Tables 2-3)."""

    passengers: int = 4
    mass_kg: tuple[float, ...] = (1.2, 6.0, 50.0, 50.0, 0.4, 40.0)
    cp_j_kg_k: tuple[float, ...] = (1007.0, 1100.0, 875.0, 900.0, 1007.0, 875.0)
    ua: dict[str, float] = field(
        default_factory=lambda: {
            "12": 4.0 * 1.0,
            "13": 3.0 * 3.0,
            "14": 2.0 * 2.0,
            "24": 0.5 * 0.05,
            "37": 50.0 * 2.0,
            "38": 1.5 * 0.1,
            "39": 1.5 * 0.1,
            "45": 4.0 * 2.0,
            "48": 1.5 * 0.1,
            "49": 1.5 * 0.1,
            "56": 4.0 * 1.0,
            "67": 50.0 * 1.0,
            "68": 1.5 * 0.1,
            "69": 1.5 * 0.1,
        }
    )
    crown_area_m2: float = 2.0
    """A37: the upper wall's outside area."""
    window_area_m2: float = 0.0
    """A27: glass the sun reaches the seat through (not given in the paper)."""
    absorptivity_upper: float = 1.0
    """Assumed: the paper doesn't print it."""
    absorptivity_seat: float = 0.0
    lower_area_m2: float = 1.0
    absorptivity_lower: float = 0.0
    flow_per_passenger_kg_s: float = 0.012
    """Assumed: the paper's stated minimum, 10 L/s a passenger."""


@dataclass(frozen=True)
class Conditions:
    """The ground case: outside, sun, supply, people and starting temperatures."""

    outside_c: float = 40.0
    sun_crown_w_m2: float = 1200.0
    sun_window_w_m2: float = 0.0
    sun_lower_w_m2: float = 0.0
    supply_c: float = 15.0
    flow_kg_s: float | None = None
    """The row's supply; its passengers at the row's per-passenger flow if not given."""
    people_w: float = 0.0
    """Sensible heat of each seated passenger (0: an empty cabin, as in the paper)."""
    start_c: tuple[float, ...] = (50.0, 50.0, 60.0, 50.0, 50.0, 50.0)


@dataclass
class Pulldown:
    """Every node's temperature against time."""

    times_s: list[float]
    temperatures_c: dict[str, list[float]]
    cabin_below: dict[str, float | None]
    """The first time the cabin air is at or below 25 and 26.7 °C, s."""

    def at(self, node: str, time_s: float) -> float:
        """Return a node's temperature at a time, interpolated."""
        return float(np.interp(time_s, self.times_s, self.temperatures_c[node]))


def _joint(t3: float, t4: float, t6: float, ua: dict[str, float]) -> float:
    """Return a joint's temperature: its walls' conductance-weighted mean."""
    total = ua["39"] + ua["49"] + ua["69"]
    return (ua["39"] * t3 + ua["49"] * t4 + ua["69"] * t6) / total


def rates(time_s: float, t: np.ndarray, row: CabinRow, case: Conditions) -> np.ndarray:
    """Return dT/dt for the six nodes (Zaparoli and de Andrade, Eqs. 1-9)."""
    del time_s  # the case is steady outside; the nodes carry the time
    t1, t2, t3, t4, t5, t6 = t
    ua = row.ua
    n = row.passengers
    t7 = case.outside_c
    t8 = t9 = _joint(t3, t4, t6, ua)
    flow = (
        case.flow_kg_s
        if case.flow_kg_s is not None
        else n * row.flow_per_passenger_kg_s
    )
    cp_air = row.cp_j_kg_k[0]
    people = n * case.people_w
    q1 = (
        n * ua["12"] * (t2 - t1)
        + ua["13"] * (t3 - t1)
        + ua["14"] * (t4 - t1)
        + flow * cp_air * (case.supply_c - t1)
        + people
    )
    q2 = (
        ua["12"] * (t1 - t2)
        + ua["24"] * (t4 - t2)
        + row.absorptivity_seat * case.sun_window_w_m2 * row.window_area_m2
    )
    q3 = (
        ua["13"] * (t1 - t3)
        + ua["37"] * (t7 - t3)
        + ua["38"] * (t8 - t3)
        + ua["39"] * (t9 - t3)
        + row.absorptivity_upper * case.sun_crown_w_m2 * BETA * row.crown_area_m2
    )
    q4 = (
        ua["14"] * (t1 - t4)
        + n * ua["24"] * (t2 - t4)
        + ua["45"] * (t5 - t4)
        + ua["48"] * (t8 - t4)
        + ua["49"] * (t9 - t4)
    )
    q5 = ua["45"] * (t4 - t5) + ua["56"] * (t6 - t5) + flow * cp_air * (t1 - t5)
    q6 = (
        ua["56"] * (t5 - t6)
        + ua["67"] * (t7 - t6)
        + ua["68"] * (t8 - t6)
        + ua["69"] * (t9 - t6)
        + row.absorptivity_lower * case.sun_lower_w_m2 * row.lower_area_m2
    )
    capacity = np.array(row.mass_kg) * np.array(row.cp_j_kg_k)
    return np.array([q1, q2, q3, q4, q5, q6]) / capacity


def pulldown(
    case: Conditions, row: CabinRow | None = None, end_s: float = 4000.0
) -> Pulldown:
    """Return the nodes' temperatures from the soak to `end_s`."""
    row = row or CabinRow()
    times = np.linspace(0.0, end_s, int(end_s // 10) + 1)
    solution = solve_ivp(
        rates,
        (0.0, end_s),
        np.array(case.start_c, dtype=float),
        t_eval=times,
        args=(row, case),
        method="RK45",
        rtol=1e-8,
        atol=1e-8,
    )
    temps = {name: solution.y[i].tolist() for i, name in enumerate(NODES)}
    return Pulldown(
        times_s=solution.t.tolist(),
        temperatures_c=temps,
        cabin_below={
            f"{limit:g}": _first_below(solution.t, solution.y[0], limit)
            for limit in (25.0, 26.7)
        },
    )


def _first_below(times: np.ndarray, temps: np.ndarray, limit: float) -> float | None:
    below = np.nonzero(temps <= limit)[0]
    return round(float(times[below[0]]), 1) if len(below) else None


def pca_needed(
    case: Conditions,
    target_c: float = 26.7,
    within_s: float = 1800.0,
    row: CabinRow | None = None,
    lowest_c: float = -30.0,
) -> float | None:
    """Return the warmest supply that brings the cabin to `target_c` in time.

    None if even `lowest_c` doesn't (more flow is needed, not colder air).
    """

    def reaches(supply: float) -> bool:
        result = pulldown(
            Conditions(**{**asdict(case), "supply_c": supply}), row, within_s
        )
        return result.temperatures_c["air"][-1] <= target_c

    if not reaches(lowest_c):
        return None
    low, high = lowest_c, case.start_c[0]
    if reaches(high):
        return high
    for _ in range(40):
        middle = (low + high) / 2
        if reaches(middle):
            low = middle
        else:
            high = middle
    return math.floor(low * 100) / 100  # rounded to the side that still reaches


def surface_heat_w(
    result: Pulldown, time_s: float, row: CabinRow | None = None
) -> float:
    """Return the heat the seat, walls and floor give the cabin air at a time, W."""
    row = row or CabinRow()
    ua = row.ua
    t1, t2, t3, t4 = (result.at(n, time_s) for n in NODES[:4])
    return (
        row.passengers * ua["12"] * (t2 - t1)
        + ua["13"] * (t3 - t1)
        + ua["14"] * (t4 - t1)
    )


def snapshots(
    case: Conditions, minutes: list[float], row: CabinRow | None = None
) -> list[dict]:
    """Return the cabin air and the surfaces' heat into it at chosen minutes.

    Each becomes a steady CFD run of the cabin with that heat on its lining
    and the same supply (part 14: gate snapshots along the pull-down).
    """
    result = pulldown(case, row, max(minutes) * 60 + 60)
    return [
        {
            "minute": m,
            "air_c": round(result.at("air", m * 60), 2),
            "upper_wall_c": round(result.at("upper_wall", m * 60), 2),
            "floor_c": round(result.at("floor", m * 60), 2),
            "surface_heat_w_per_row": round(surface_heat_w(result, m * 60, row)),
        }
        for m in minutes
    ]


def gate_scenarios(room, base, case: Conditions, minutes: list[float], row=None):
    """Return a cabin room's steady scenarios at chosen minutes of the pull-down.

    The surfaces' heat into the air per passenger (the model's row scaled to the
    room's seats) becomes the room's equipment (its lining and floor sources),
    the supply is the PCA's at the row's flow per passenger, and the cabin is
    empty, as in the model. Each is an ordinary steady run (part 14, C95).
    """
    from simulation.air_properties import density_kg_m3

    row = row or CabinRow()
    seats = sum(p.people() for p in room.people) or row.passengers
    per_passenger = row.flow_per_passenger_kg_s
    flow_m3_h = seats * per_passenger / density_kg_m3(101.325, case.supply_c) * 3600
    found = []
    for shot in snapshots(case, minutes, row):
        heat = shot["surface_heat_w_per_row"] / row.passengers * seats
        scenario = base.model_copy(
            update={
                "supply_c": case.supply_c,
                "supply_flow_m3_h": round(flow_m3_h, 1),
                "outdoor_c": case.outside_c,
                "people": 0,
                "equipment_w": max(heat, 0.0),
                "cabin_pressure_kpa": None,
            }
        )
        found.append((shot, scenario))
    return found


def run_snapshots(
    room_id: str, case: Conditions, minutes: list[float], mesh: str, cores: int
):
    """Run CFD at each snapshot and return the model's air against the CFD's."""
    from simulation.case.run_simulation import run_simulation
    from simulation.rooms import find_resolved
    from simulation.runs import (
        RunRequest,
        create_run,
        read_status,
        read_summary,
        run_folder,
    )

    resolved = find_resolved(room_id)
    rows = []
    for shot, scenario in gate_scenarios(
        resolved.room, resolved.scenario, case, minutes
    ):
        status = create_run(
            RunRequest(
                room=resolved.room,
                scenario=scenario,
                mesh=mesh,
                scenario_name=f"gate minute {shot['minute']:g}",
            ),
            state="running",
        )
        folder = run_folder(status.id)
        run_simulation(folder, cores)
        summary = (
            read_summary(folder) if read_status(folder).state == "succeeded" else {}
        )
        rows.append(
            {
                **shot,
                "run": status.id,
                "equipment_w": scenario.equipment_w,
                "cfd_occupied_c": (summary.get("occupied") or {})
                .get("air_c", {})
                .get("mean"),
                "cfd_exhaust_c": summary.get("exhaust_c"),
                "energy_pct": (summary.get("energy") or {}).get("error_pct"),
            }
        )
        print(json.dumps(rows[-1]), flush=True)
    return rows


def main(argv: list[str] | None = None) -> int:
    """Print a pull-down, the PCA temperature needed, or snapshot loads."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outside-c", type=float, default=40.0)
    parser.add_argument("--sun", type=float, default=1200.0, help="W/m² on the crown")
    parser.add_argument("--supply-c", type=float, default=15.0)
    parser.add_argument("--soak-c", type=float, default=50.0)
    parser.add_argument("--people-w", type=float, default=0.0)
    parser.add_argument("--target-c", type=float, default=26.7)
    parser.add_argument("--within-min", type=float, default=30.0)
    parser.add_argument("--snapshots", default="0,5,10,20,30")
    parser.add_argument("--cfd", metavar="ROOM", help="Also run the snapshots in CFD")
    parser.add_argument("--mesh", default="coarse")
    parser.add_argument("--cores", type=int, default=1)
    args = parser.parse_args(argv)
    case = Conditions(
        outside_c=args.outside_c,
        sun_crown_w_m2=args.sun,
        supply_c=args.supply_c,
        people_w=args.people_w,
        start_c=(args.soak_c,) * 2 + (args.soak_c + 10,) + (args.soak_c,) * 3,
    )
    result = pulldown(case, end_s=max(4000.0, args.within_min * 60))
    minutes = [float(m) for m in args.snapshots.split(",")]
    print(
        json.dumps(
            {
                "cabin_below_s": result.cabin_below,
                "air_c_every_500_s": [
                    round(result.at("air", t), 2) for t in range(0, 4001, 500)
                ],
                "pca_supply_c_needed": pca_needed(
                    case, args.target_c, args.within_min * 60
                ),
                "snapshots": snapshots(case, minutes),
            },
            indent=2,
        )
    )
    if args.cfd:
        run_snapshots(args.cfd, case, minutes, args.mesh, args.cores)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
