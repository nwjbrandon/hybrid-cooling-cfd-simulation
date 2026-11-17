"""Simulate a room from the command line and print the summary.

Usage: `python -m simulation.case ROOM [--mesh coarse] [--cores N]
[--scenario NAME]`, where ROOM is a room id from `rooms/` or a path to a room
file (YAML or JSON), and NAME one of its named scenarios.
"""

import argparse
import json
import os
from pathlib import Path
from typing import get_args

from simulation.case.mesh_grid import MeshPreset
from simulation.case.run_simulation import run_simulation
from simulation.room_source import resolve_file
from simulation.rooms import ROOM_SUFFIXES, ROOMS_DIR, find_resolved
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    read_summary,
    run_folder,
)


def main() -> None:
    """Create a run for the room, run it here, and print where it ended up."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room", help="Room id or path to a room YAML or JSON file")
    parser.add_argument("--mesh", choices=get_args(MeshPreset), default="coarse")
    parser.add_argument("--cores", type=int, default=_default_cores())
    parser.add_argument("--scenario", help="A named scenario in the room file")
    parser.add_argument(
        "--warm-start", help="A finished run on the same mesh to start from"
    )
    args = parser.parse_args()

    path = Path(args.room)
    if path.suffix in ROOM_SUFFIXES:
        library = ROOMS_DIR if path.resolve().is_relative_to(ROOMS_DIR) else path.parent
        resolved = resolve_file(path, library=library)
    else:
        resolved = find_resolved(args.room)
    room, scenario = resolved.room, resolved.scenario
    if args.scenario:
        named = resolved.find_scenario(args.scenario)
        room, scenario = named.room or room, named.scenario
    request = RunRequest(
        room=room,
        scenario=scenario,
        mesh=args.mesh,
        scenario_name=args.scenario,
        warm_start_from=args.warm_start,
    )
    status = create_run(request, state="running")
    folder = run_folder(status.id)
    named = f", scenario {args.scenario}" if args.scenario else ""
    print(f"Run {status.id}: {room.name}{named}, {args.mesh} mesh, {args.cores} cores")
    run_simulation(folder, args.cores)
    final = read_status(folder)
    if final.state != "succeeded":
        raise SystemExit(f"Run failed:\n{final.error}")
    print(json.dumps(read_summary(folder), indent=2))


def _default_cores() -> int:
    configured = os.environ.get("SIMULATION_MAX_CORES", "")
    return int(configured) if configured else (os.cpu_count() or 1)


if __name__ == "__main__":
    main()
