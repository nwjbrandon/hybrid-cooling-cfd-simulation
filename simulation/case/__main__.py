"""Simulate a room from the command line and print the summary.

Usage: `python -m simulation.case ROOM [--mesh coarse] [--cores N]`, where ROOM is
a room id from `rooms/` or a path to a room file (YAML or JSON).
"""

import argparse
import json
import os
from pathlib import Path

from simulation.case.run_simulation import run_simulation
from simulation.rooms import ROOM_SUFFIXES, find_room, load_room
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
    parser.add_argument(
        "--mesh", choices=["coarse", "medium", "fine"], default="coarse"
    )
    parser.add_argument("--cores", type=int, default=_default_cores())
    args = parser.parse_args()

    path = Path(args.room)
    room = load_room(path) if path.suffix in ROOM_SUFFIXES else find_room(args.room)
    request = RunRequest(room=room, scenario=room.default_scenario(), mesh=args.mesh)
    status = create_run(request, state="running")
    folder = run_folder(status.id)
    print(f"Run {status.id}: {room.name}, {args.mesh} mesh, {args.cores} cores")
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
