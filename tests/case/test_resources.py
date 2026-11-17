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
