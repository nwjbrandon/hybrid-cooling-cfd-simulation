"""Measure and guard a run's memory (part 12, section 8).

A thread samples the resident memory of the run's process and everything it
starts (OpenFOAM tools, `mpirun` and its ranks) and keeps the peak per stage.
Before solving, the run's peak is estimated from its cells and ranks and
compared with the memory the container has, so an oversized run is refused
with the numbers instead of being killed by the kernel without a word.
"""

import os
import threading
from pathlib import Path

import psutil

SAMPLE_SECONDS = 0.5
BYTES_PER_CELL = 4_000
"""Peak solver memory per cell: the data hall (205,542 cells, 4 ranks) peaked at
1,400 MB against the office's 782 MB on 4 ranks, about 3.8 kB a cell (PR 12):
buoyancy, three scalars, averaged fields and the sources all add to plain RANS."""
RANK_OVERHEAD_MB = 110
"""Memory each MPI rank takes before its share of the mesh: the office's solve
peaked at 470, 585, 782 and 1,200 MB on 1, 2, 4 and 8 ranks (PR 12)."""
BASE_MB = 360
"""The run process and mpirun: the same runs' intercept."""
GUARD_SHARE = 0.8
CGROUP_LIMIT = Path("/sys/fs/cgroup/memory.max")


class MemoryGuardError(RuntimeError):
    """The run would need more memory than the machine has."""


class MemoryMonitor:
    """Sample this process tree's memory in the background; keep peaks by stage."""

    def __init__(self, interval: float = SAMPLE_SECONDS) -> None:
        """Start sampling every `interval` seconds."""
        self.interval = interval
        self.peaks_mb: dict[str, float] = {}
        self.current: str | None = None
        self._stop = threading.Event()
        self._process = psutil.Process()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stage(self, name: str) -> None:
        """Count samples from now on towards stage `name`."""
        self.current = name
        self._sample()

    def stop(self) -> dict[str, float]:
        """Stop sampling and return the peak MB per stage."""
        self._stop.set()
        self._thread.join(timeout=5)
        return {name: round(mb) for name, mb in self.peaks_mb.items()}

    def peak_mb(self) -> float:
        """Return the highest sample so far, over every stage."""
        return max(self.peaks_mb.values(), default=0.0)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self._sample()

    def _sample(self) -> None:
        if self.current is None:
            return
        used = tree_rss_mb(self._process)
        if used > self.peaks_mb.get(self.current, 0.0):
            self.peaks_mb[self.current] = used


def tree_rss_mb(process: psutil.Process) -> float:
    """Return the resident memory of a process and all its descendants, MB."""
    total = 0
    for item in [process, *process.children(recursive=True)]:
        try:
            total += item.memory_info().rss
        except psutil.NoSuchProcess, psutil.AccessDenied:
            continue
    return total / 1e6


def available_mb() -> float:
    """Return the memory this container may use: its cgroup limit, else the RAM."""
    total = psutil.virtual_memory().total / 1e6
    try:
        limit = CGROUP_LIMIT.read_text().strip()
    except OSError:
        return total
    return total if limit == "max" else min(total, int(limit) / 1e6)


def estimate_peak_mb(cells: int, ranks: int) -> float:
    """Return the estimated peak memory of a solve, MB."""
    return BASE_MB + ranks * RANK_OVERHEAD_MB + cells * BYTES_PER_CELL / 1e6


def check_memory(cells: int, ranks: int, available: float | None = None) -> float:
    """Return the estimate, or refuse a run over 80 % of the available memory.

    Raises:
        MemoryGuardError: The estimate is over the limit; the message says what
            to do instead.
    """
    estimate = estimate_peak_mb(cells, ranks)
    # On a cluster the ranks spread over `SIMULATION_NODES` machines alike.
    nodes = max(int(os.environ.get("SIMULATION_NODES", "1") or 1), 1)
    machine = available if available is not None else available_mb()
    limit = GUARD_SHARE * machine * nodes
    if estimate > limit:
        raise MemoryGuardError(
            f"This run needs about {estimate / 1000:.1f} GB ({cells:,} cells on "
            f"{ranks} ranks), over 80 % of the {limit / GUARD_SHARE / 1000:.1f} GB "
            "available. Use a coarser mesh, or run it on a bigger machine."
        )
    return estimate


def killed_for_memory(returncode: int | None, log_tail: str) -> bool:
    """Return whether a tool was killed by the kernel (SIGKILL), as for memory."""
    return returncode in (-9, 137) or "signal 9 (Killed)" in log_tail


def out_of_memory_message(stage: str, peak_mb: float) -> str:
    """Return the plain status message for a run killed for memory."""
    return (
        f"Ran out of memory while {stage.lower()} (peak {peak_mb / 1000:.1f} GB "
        f"of {available_mb() / 1000:.1f} GB). Use a coarser mesh or a bigger machine."
    )


CORE_SECONDS_PER_CELL_ITERATION = 5e-6
"""Measured on the laptop: the office 4.7 µs, the data hall 5.0 µs (PR 12)."""
TYPICAL_ITERATIONS = 4000


def estimate_hours(cells: int, ranks: int) -> float:
    """Return a run's rough solve time in hours, from measured pace."""
    seconds = cells * TYPICAL_ITERATIONS * CORE_SECONDS_PER_CELL_ITERATION / ranks
    return seconds / 3600


def check_budget(cells: int, budget: int, ranks: int) -> None:
    """Refuse a facility run over its cell budget, with what it would take.

    Raises:
        MemoryGuardError: Over budget.
    """
    if cells <= budget:
        return
    raise MemoryGuardError(
        f"This room needs {cells:,} cells on the facility mesh, over the "
        f"{budget:,}-cell budget: about {estimate_peak_mb(cells, ranks) / 1000:.0f} GB "
        f"and {estimate_hours(cells, ranks):.1f} hours on {ranks} ranks. Simplify "
        "the room (fewer distinct device positions), or split it into spaces."
    )
