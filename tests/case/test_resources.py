import subprocess
import sys
import time

import pytest

from simulation.case.resources import (
    MemoryGuardError,
    MemoryMonitor,
    check_memory,
    estimate_peak_mb,
    killed_for_memory,
)


def test_guard_passes_small_runs_and_refuses_big_ones():
    assert check_memory(50_000, 4, available=8_000) == estimate_peak_mb(50_000, 4)
    with pytest.raises(MemoryGuardError, match="3,000,000 cells on 8 ranks"):
        check_memory(3_000_000, 8, available=8_000)


def test_killed_for_memory():
    assert killed_for_memory(-9, "")
    assert killed_for_memory(1, "rank 2 exited on signal 9 (Killed).")
    assert not killed_for_memory(1, "FOAM FATAL ERROR")


def test_monitor_counts_children_by_stage():
    monitor = MemoryMonitor(interval=0.05)
    monitor.stage("Idle")
    time.sleep(0.15)
    monitor.stage("Child")
    child = subprocess.Popen(
        [sys.executable, "-c", "x = bytearray(200_000_000); import time; time.sleep(1)"]
    )
    time.sleep(0.8)
    child.wait()
    peaks = monitor.stop()
    assert peaks["Child"] >= peaks["Idle"] + 150  # the child's 200 MB


def test_facility_budget_refuses_with_time_and_memory():
    from simulation.case.resources import check_budget, estimate_hours

    check_budget(2_000_000, 3_000_000, 8)
    with pytest.raises(
        MemoryGuardError,
        match=r"4,000,000 cells.*about 23 GB and 0\.3 hours on 64 ranks",
    ):
        check_budget(4_000_000, 3_000_000, 64)
    assert estimate_hours(43_000, 4) == pytest.approx(0.06, abs=0.01)


def test_departure_hall_needs_more_than_a_laptop():
    from simulation.case.mesh_grid import FACILITY_CELL_BUDGET, grid_for_room
    from simulation.rooms import find_room

    cells = grid_for_room(find_room("departure-hall"), "facility").cell_count
    assert cells < FACILITY_CELL_BUDGET
    with pytest.raises(MemoryGuardError):
        check_memory(cells, 8, available=8_000)
    check_memory(cells, 64, available=128_000)  # a c7g.16xlarge
