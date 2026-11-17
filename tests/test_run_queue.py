import threading
import time

import pytest

from simulation import run_queue as module
from simulation.run_queue import RunQueue
from simulation.runs import (
    RunRequest,
    create_run,
    read_status,
    run_folder,
    update_status,
    write_status,
)


@pytest.fixture
def make_run(tmp_path, box_room):
    def make():
        request = RunRequest(room=box_room, scenario=box_room.default_scenario())
        return create_run(request, tmp_path).id

    return make


class FakeProcess:
    pid = 0

    def __init__(self, command, **_):
        self.command = command

    def wait(self):
        return 0


def test_start_recovers_interrupted_runs(tmp_path, make_run, monkeypatch):
    running, waiting, elsewhere = make_run(), make_run(), make_run()
    folder = run_folder(running, tmp_path)
    old = read_status(folder).model_copy(
        update={"state": "running", "updated_at": "2020-01-01T00:00:00+00:00"}
    )
    write_status(folder, old)
    update_status(run_folder(elsewhere, tmp_path), state="running")
    started = []

    def fake_popen(command, **_):
        started.append(command)
        return FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)
    queue = RunQueue(cores=2, runs_dir=tmp_path)
    queue.start()
    for _ in range(100):  # the worker imports the mesh code to size the run
        if started:
            break
        time.sleep(0.05)
    assert (
        read_status(run_folder(running, tmp_path)).error == "Interrupted by a restart"
    )
    assert read_status(run_folder(elsewhere, tmp_path)).state == "running"
    assert started
    assert started[0][-3:-1] == [str(tmp_path / waiting), "--cores"]


def test_stop_removes_a_waiting_run(tmp_path, make_run):
    queue = RunQueue(cores=1, runs_dir=tmp_path)
    run_id = make_run()
    queue._waiting.append(run_id)
    queue.stop(run_id)
    assert not queue._waiting
    assert read_status(run_folder(run_id, tmp_path)).state == "stopped"


def test_stop_kills_the_running_group(tmp_path, make_run, monkeypatch):
    queue = RunQueue(cores=1, runs_dir=tmp_path)
    run_id = make_run()
    queue._running = {run_id: (FakeProcess([]), 1)}
    killed = []
    monkeypatch.setattr(module.os, "killpg", lambda pid, sig: killed.append(pid))
    queue.stop(run_id)
    assert killed == [0]


def test_worker_skips_a_run_no_longer_queued(tmp_path, make_run, monkeypatch):
    run_id = make_run()
    update_status(run_folder(run_id, tmp_path), state="running")
    started = []
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda command, **_: started.append(command)
    )
    queue = RunQueue(cores=1, runs_dir=tmp_path)
    queue.submit(run_id)
    queue._thread.start()
    queue._thread.join(timeout=0.3)
    assert started == []


class SlowProcess(FakeProcess):
    def __init__(self, command, **_):
        super().__init__(command)
        self.done = threading.Event()

    def wait(self):
        self.done.wait(2)
        return 0


def test_small_runs_share_the_cores_and_a_big_one_waits(
    tmp_path, make_run, monkeypatch
):
    small_a, small_b, big = make_run(), make_run(), make_run()
    ranks = {small_a: 2, small_b: 2, big: 8}
    monkeypatch.setattr(
        module, "ranks_for_run", lambda folder, cores: ranks[folder.name]
    )
    started = []

    def fake_popen(command, **_):
        process = SlowProcess(command)
        started.append(process)
        return process

    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)
    queue = RunQueue(cores=8, runs_dir=tmp_path)
    for run_id in (small_a, small_b, big):
        queue._waiting.append(run_id)
    with queue._lock:
        queue._start_what_fits()
    assert [p.command[-3] for p in started] == [
        str(tmp_path / small_a),
        str(tmp_path / small_b),
    ]
    assert queue.free_cores() == 4
    assert list(queue._waiting) == [big]  # 8 ranks don't fit in 4 free cores
    for process in started:
        process.done.set()
    queue._thread.start()
    queue._wake.set()
    for _ in range(50):
        if len(started) == 3:
            break
        time.sleep(0.05)
    assert started[-1].command[-3] == str(tmp_path / big)
