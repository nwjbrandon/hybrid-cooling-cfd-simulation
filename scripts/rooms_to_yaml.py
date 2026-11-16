"""Convert room JSON files to YAML, once.

Usage: `PYTHONPATH=. uv run python scripts/rooms_to_yaml.py rooms/*.json`.

Each file is validated as a `Room` and written next to it as `.yaml`, with
coordinates on one line. Comments on assumed values are added by hand after.
"""

import sys
from pathlib import Path

from simulation.rooms import load_room, room_yaml


def main(paths: list[str]) -> None:
    """Write a `.yaml` beside each JSON room file."""
    for name in paths:
        path = Path(name)
        target = path.with_suffix(".yaml")
        target.write_text(room_yaml(load_room(path)))
        print(f"{path} -> {target}")


if __name__ == "__main__":
    main(sys.argv[1:])
