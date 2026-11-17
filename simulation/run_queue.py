"""Run CFD simulations from a queue, several at once when they are small.

Each run gets the MPI ranks its size is worth (`cores_for`: past a point, more
ranks only add talking), and runs start in order while their ranks fit in the
free cores. A big run takes every core, as before; a sweep of small rooms runs
side by side instead of one after another (part 12, section 4).
"""

import os
import signal
import subprocess
import sys
import threading
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

from simulation.runs import (
    finish_stages,
    list_runs,
    read_request,
    read_status,
    run_folder,
    runs_dir_or_default,
)

# A running simulation updates its status every few seconds; one silent for
# longer was cut off by a restart rather than run by another process.
STALE_SECONDS = 60


def _silent(updated_at: str) -> bool:
    age = datetime.now(UTC) - datetime.fromisoformat(updated_at)
    return age.total_seconds() > STALE_SECONDS


def ranks_for_run(folder: Path, cores: int) -> int:
    """Return the ranks a queued run will use, from its grid's cell count."""
    from simulation.case.mesh_grid import grid_for_room
    from simulation.case.run_simulation import cores_for

    try:
        request = read_request(folder)
        cells = grid_for_room(request.room, request.mesh).cell_count
    except OSError, ValueError:
        return cores
    return cores_for(cells, cores)


class RunQueue:
    """A first-in, first-out queue that shares the cores between runs."""

    def __init__(self, cores: int, runs_dir: Path | None = None) -> None:
        """Create a queue with `cores` cores to share."""
        self.cores = cores
        self.runs_dir = runs_dir_or_default(runs_dir)
        self._waiting: deque[str] = deque()
        self._running: dict[str, tuple[subprocess.Popen, int]] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._work, daemon=True)

    def start(self) -> None:
        """Recover runs left by a restart, then start the worker thread."""
        for status in reversed(list_runs(self.runs_dir)):
            folder = self.runs_dir / status.id
            if status.state == "running" and _silent(status.updated_at):
                finish_stages(
                    folder,
                    state="failed",
                    stage="Failed",
                    error="Interrupted by a restart",
                )
            elif status.state == "queued":
                self._waiting.append(status.id)
        self._thread.start()
        self._wake.set()

    def submit(self, run_id: str) -> None:
        """Add a queued run to the back of the queue."""
        with self._lock:
            self._waiting.append(run_id)
        self._wake.set()

    def stop(self, run_id: str) -> None:
        """Stop a running run, or take a waiting one out of the queue."""
        with self._lock:
            if run_id in self._waiting:
                self._waiting.remove(run_id)
            elif run_id in self._running:
                os.killpg(self._running[run_id][0].pid, signal.SIGTERM)
        folder = run_folder(run_id, self.runs_dir)
        if read_status(folder).state in ("queued", "running"):
            finish_stages(folder, state="stopped", stage="Stopped")

    def free_cores(self) -> int:
        """Return the cores no running run is using."""
        return self.cores - sum(ranks for _, ranks in self._running.values())

    def _work(self) -> None:
        while True:
            self._wake.wait()
            with self._lock:
                self._wake.clear()
                self._start_what_fits()

    def _start_what_fits(self) -> None:
        """Start waiting runs in order while the next one's ranks fit."""
        while self._waiting:
            run_id = self._waiting[0]
            folder = self.runs_dir / run_id
            if not (folder / "status.json").exists() or (
                read_status(folder).state != "queued"
            ):
                self._waiting.popleft()
                continue
            ranks = ranks_for_run(folder, self.cores)
            if self._running and ranks > self.free_cores():
                return  # wait for cores; first in, first out
            self._waiting.popleft()
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "simulation.case.run_simulation",
                    str(folder),
                    "--cores",
                    str(ranks),
                ],
                start_new_session=True,
            )
            self._running[run_id] = (process, ranks)
            threading.Thread(
                target=self._finish, args=(run_id, process), daemon=True
            ).start()

    def _finish(self, run_id: str, process: subprocess.Popen) -> None:
        process.wait()
        with self._lock:
            self._running.pop(run_id, None)
        self._wake.set()
