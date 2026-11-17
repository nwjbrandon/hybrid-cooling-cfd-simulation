r"""Level B of the terminal: CFD of one space, boundaries from the network (part 08).

Each opening to a neighbour becomes an O1 opening whose air beyond (its
temperature, CO2 and pressure above still outdoor air at the room's floor)
comes from the network, which exchanges pressure, the most stable coupling
[WangChen07]. A connection only partly open is narrowed to its open share.
When the run finishes, its occupied/exhaust split, the air beside each
opening and its roof rise go back into the network (`DrillResult`), which
solves again so the neighbours see it. Network and CFD alternate until the
network's flows through the space's openings change by less than 5 %.

    python -m simulation.terminal_drill network rooms/terminals/demo-terminal.yaml
    python -m simulation.terminal_drill drill rooms/terminals/demo-terminal.yaml \\
        arrivals --mesh facility --passes 3
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np

from simulation.room import Room
from simulation.runs import (
    RunRequest,
    TerminalTag,
    list_runs,
    read_request,
    read_status,
    read_summary,
    runs_dir_or_default,
)
from simulation.terminal import Link, ResolvedTerminal, load_terminal
from simulation.terminal_network import (
    DrillResult,
    Network,
    NetworkResult,
    occupied_top_m,
)

FLOW_CHANGE = 0.05


def space_links(terminal: ResolvedTerminal, space_id: str) -> list[tuple[Link, int]]:
    """Return each connection touching a space, with which side it is (0 = a)."""
    found = []
    for link in terminal.links:
        if link.a.space == space_id:
            found.append((link, 0))
        elif link.b is not None and link.b.space == space_id:
            found.append((link, 1))
    return found


def link_flows(result: NetworkResult, terminal: ResolvedTerminal, space_id: str):
    """Return the network's exchange through each of a space's openings, m³/s."""
    by_name = {r.name: r for r in result.links}
    flows = {}
    for link, side in space_links(terminal, space_id):
        found = by_name.get(link.name)
        if found is None:
            continue
        opening = link.a.opening if side == 0 else link.b.opening
        flows[opening.name] = round((found.a_to_b_m3_s + found.b_to_a_m3_s) / 2, 4)
    return flows


def drill_room(network: Network, space_id: str) -> Room:
    """Return the space's room with each opening's air beyond from the network.

    The network must have been solved (`network.x`).
    """
    terminal = network.terminal
    room = terminal.rooms[space_id]
    pressure, temps = network._state(network.x)
    co2 = network._co2(network.x, *_flows(network))
    origins = {s.id: s.origin for s in terminal.terminal.spaces}
    z0 = origins[space_id][2]
    sides = {}
    for link, side in space_links(terminal, space_id):
        mine = link.a if side == 0 else link.b
        other = link.b if side == 0 else link.a
        sides[mine.opening.name] = (link, other)
    openings = []
    for opening in room.openings:
        if opening.name not in sides:
            openings.append(opening)
            continue
        link, other = sides[opening.name]
        fraction = link.open_fraction
        if fraction <= 0:
            openings.append(opening.model_copy(update={"state": "closed"}))
            continue
        size = tuple(v * fraction if i < 2 else v for i, v in enumerate(opening.size))
        update: dict = {"size": size, "state": "open"}
        if other is not None:
            n = network.index[other.space]
            mid = np.array([z0 + opening.centre[2]])
            zone = int(network._zone_at(np.array([n]), mid)[0])
            beyond = float(temps[zone])
            drill = network.drills.get(other.space)
            if drill is not None:
                beyond += drill.side_k.get(other.opening.name, 0.0)
            floor = np.array([z0])
            p_n = network._pressure_at(pressure, temps, np.array([n]), floor)[0]
            outdoors = len(network.space_ids)
            p_o = network._pressure_at(pressure, temps, np.array([outdoors]), floor)[0]
            update |= {
                "model": "O1",
                "outside_c": round(beyond, 3),
                "outside_co2_ppm": round(max(float(co2[zone]), 0.0), 1),
                "outside_pressure_pa": round(float(p_n - p_o), 4),
            }
        openings.append(opening.model_copy(update=update))
    return room.model_copy(
        update={
            "openings": openings,
            "name": f"{room.name} ({terminal.terminal.name})",
        }
    )


def _flows(network: Network):
    q, _, zone_a, zone_b, _, _ = network.strip_flows(network.x)
    return q, zone_a, zone_b


def drill_request(
    terminal: ResolvedTerminal,
    space_id: str,
    mesh: str = "facility",
    drills: dict[str, DrillResult] | None = None,
) -> tuple[RunRequest, NetworkResult]:
    """Return the run request for a drill-down of a space, and the network it used.

    Raises:
        KeyError: No such space.
        ValueError: The network didn't converge.
    """
    terminal.space(space_id)
    network = Network(terminal, drills)
    result = network.solve()
    if not result.converged:
        raise ValueError("The terminal network didn't converge")
    room = drill_room(network, space_id)
    tag = TerminalTag(
        terminal=terminal.terminal.id,
        space=space_id,
        scenario=terminal.scenario_name,
        network_room_c=result.space(space_id).room_c,
        network_flows=link_flows(result, terminal, space_id),
    )
    request = RunRequest(
        room=room,
        scenario=terminal.scenarios[space_id],
        mesh=mesh,
        terminal=tag,
    )
    return request, result


def drill_result(folder: Path) -> DrillResult:
    """Read what a finished drill-down run tells the network.

    Raises:
        ValueError: The run has no summary.
    """
    summary = read_summary(folder)
    if not summary:
        raise ValueError(f"{folder.name} has no summary")
    request = read_request(folder)
    supply = float(summary["estimate"]["supply_c"])
    exhaust = float(summary["exhaust_c"])
    occupied = float(summary["occupied"]["air_c"]["mean"])
    share = (
        (occupied - supply) / (exhaust - supply) if abs(exhaust - supply) > 0.1 else 1
    )
    air = summary.get("air_quality") or {}
    outdoor = air.get("outdoor_co2_ppm", 0.0)
    exhaust_co2 = air.get("exhaust_co2_ppm", outdoor) - outdoor
    occupied_co2 = (air.get("co2_ppm") or {}).get("mean", outdoor) - outdoor
    co2_share = occupied_co2 / exhaust_co2 if exhaust_co2 > 1 else 1.0
    sides = {
        o["name"]: round(o["inside_c"] - exhaust, 3)
        for o in summary.get("openings") or []
        if "inside_c" in o
    }
    flows = {o["name"]: o["exchange_m3_s"] for o in summary.get("openings") or []}
    return DrillResult(
        run_id=folder.name,
        occupied_share=round(share, 4),
        co2_share=round(co2_share, 4),
        side_k=sides,
        roof_rise_k=roof_rise_k(request.room, summary),
        exhaust_c=exhaust,
        occupied_c=occupied,
        opening_flows=flows,
    )


def roof_rise_k(room: Room, summary: dict) -> float | None:
    """Return the CFD's roof zone less occupied zone, by the network's split."""
    top = occupied_top_m(room)
    profile = (summary.get("stratification") or {}).get("profile") or []
    if top is None or not profile:
        return None
    below = [t for z, t in profile if z <= top]
    above = [t for z, t in profile if z > top]
    if not below or not above:
        return None
    return round(sum(above) / len(above) - sum(below) / len(below), 3)


def find_drills(
    terminal_id: str, scenario: str | None, runs_dir: Path | None = None
) -> dict[str, DrillResult]:
    """Return each space's latest finished drill-down for a terminal and scenario."""
    folder = runs_dir_or_default(runs_dir)
    drills: dict[str, DrillResult] = {}
    for status in list_runs(folder):  # newest first
        if status.state != "succeeded":
            continue
        try:
            request = read_request(folder / status.id)
        except OSError, ValueError:
            continue
        tag = request.terminal
        if tag is None or tag.terminal != terminal_id or tag.scenario != scenario:
            continue
        if tag.space in drills:
            continue
        try:
            drills[tag.space] = drill_result(folder / status.id)
        except KeyError, ValueError:
            continue
    return drills


def flow_change(before: dict[str, float], after: dict[str, float]) -> float:
    """Return the largest relative change in an opening's exchange."""
    changes = [
        abs(after[name] - flow) / max(flow, 1e-3)
        for name, flow in before.items()
        if name in after
    ]
    return max(changes, default=0.0)


def couple(
    path: Path,
    space_id: str,
    scenario: str | None = None,
    mesh: str = "facility",
    cores: int = 1,
    passes: int = 3,
) -> list[dict]:
    """Alternate network and CFD for a space until its flows settle.

    Returns one record per pass: the run, the network before and after it, and
    the change in the space's opening flows.
    """
    from simulation.case.run_simulation import run_simulation
    from simulation.runs import create_run, run_folder

    terminal = load_terminal(path, scenario)
    drills = find_drills(terminal.terminal.id, scenario)
    records = []
    for number in range(1, passes + 1):
        request, before = drill_request(terminal, space_id, mesh, drills)
        status = create_run(request, state="running")
        folder = run_folder(status.id)
        print(f"Pass {number}: run {status.id} ({mesh}, {cores} cores)", flush=True)
        run_simulation(folder, cores)
        if read_status(folder).state != "succeeded":
            raise SystemExit(f"Run failed:\n{read_status(folder).error}")
        drills[space_id] = drill_result(folder)
        after = Network(terminal, drills).solve()
        flows_after = link_flows(after, terminal, space_id)
        change = flow_change(request.terminal.network_flows, flows_after)
        drill = drills[space_id]
        record = {
            "pass": number,
            "run": status.id,
            "network_before_c": before.space(space_id).room_c,
            "cfd_occupied_c": drill.occupied_c,
            "cfd_exhaust_c": drill.exhaust_c,
            "network_after_c": after.space(space_id).room_c,
            "roof_before_c": before.space(space_id).roof_c,
            "roof_after_c": after.space(space_id).roof_c,
            "mixing_share": _mixing_share(terminal, drills, space_id),
            "flows_before": request.terminal.network_flows,
            "flows_cfd": drill.opening_flows,
            "flows_after": flows_after,
            "flow_change": round(change, 3),
        }
        print(json.dumps(record, indent=2), flush=True)
        records.append(record)
        if change < FLOW_CHANGE:
            break
    return records


def _mixing_share(
    terminal: ResolvedTerminal, drills: dict[str, DrillResult], space_id: str
) -> float | None:
    network = Network(terminal, drills)
    network.solve()
    s = network.index[space_id]
    if network.lower[s] == network.upper[s]:
        return None
    supply = network.loads[space_id].supply_flow_m3_s()
    return round(network.mixing[s] / supply, 3) if supply else None


def network_table(result: NetworkResult) -> str:
    """Return the network's answer as a plain table."""
    lines = [
        f"{'space':16} {'room':>6} {'roof':>6} {'load kW':>8} {'spare kW':>8} "
        f"{'PMV':>6} {'CO2':>5}  flag"
    ]
    for s in result.spaces:
        roof = f"{s.roof_c:6.1f}" if s.roof_c is not None else "     -"
        pmv = s.pmv_fans if s.pmv_fans is not None else s.pmv_still
        lines.append(
            f"{s.id:16} {s.room_c:6.1f} {roof} {s.load_w / 1000:8.1f} "
            f"{s.spare_w / 1000:8.1f} {pmv:6.2f} {s.co2_ppm:5d}  {s.flag}"
        )
    lines.append(
        f"total load {result.total_load_w / 1000:.0f} kW; solved in "
        f"{result.seconds * 1000:.0f} ms "
        f"({'converged' if result.converged else 'NOT converged'})"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Solve a terminal's network, or drill into one of its spaces."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    net = commands.add_parser("network", help="Solve the network and print it")
    net.add_argument("terminal", type=Path)
    net.add_argument("--scenario")
    net.add_argument("--json", action="store_true")
    drill = commands.add_parser("drill", help="Couple CFD of one space to the network")
    drill.add_argument("terminal", type=Path)
    drill.add_argument("space")
    drill.add_argument("--scenario")
    drill.add_argument("--mesh", default="facility")
    drill.add_argument("--cores", type=int, default=os.cpu_count() or 1)
    drill.add_argument("--passes", type=int, default=3)
    args = parser.parse_args(argv)
    if args.command == "network":
        terminal = load_terminal(args.terminal, args.scenario)
        result = Network(
            terminal, find_drills(terminal.terminal.id, args.scenario)
        ).solve()
        if args.json:
            from dataclasses import asdict

            print(json.dumps(asdict(result), indent=2))
        else:
            print(network_table(result))
        return 0
    couple(args.terminal, args.space, args.scenario, args.mesh, args.cores, args.passes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
