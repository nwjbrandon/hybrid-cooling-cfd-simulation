"""Run CFD simulations one at a time, each in its own process group."""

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


class RunQueue:
    """A first-in, first-out queue with one worker thread.

    One run at a time keeps every core on that run; MPI runs side by side would
    only slow each other down.
    """

    def __init__(self, cores: int, runs_dir: Path | None = None) -> None:
        """Create a queue that gives each run `cores` MPI ranks."""
        self.cores = cores
        self.runs_dir = runs_dir_or_default(runs_dir)
        self._waiting: deque[str] = deque()
        self._running: tuple[str, subprocess.Popen] | None = None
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
            elif self._running and self._running[0] == run_id:
                os.killpg(self._running[1].pid, signal.SIGTERM)
        folder = run_folder(run_id, self.runs_dir)
        if read_status(folder).state in ("queued", "running"):
            finish_stages(folder, state="stopped", stage="Stopped")

    def _work(self) -> None:
        while True:
            self._wake.wait()
            with self._lock:
                if not self._waiting:
                    self._wake.clear()
                    continue
                run_id = self._waiting.popleft()
                folder = self.runs_dir / run_id
                if not (folder / "status.json").exists() or (
                    read_status(folder).state != "queued"
                ):
                    continue
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "simulation.case.run_simulation",
                        str(folder),
                        "--cores",
                        str(self.cores),
                    ],
                    start_new_session=True,
                )
                self._running = (run_id, process)
            process.wait()
            with self._lock:
                self._running = None
