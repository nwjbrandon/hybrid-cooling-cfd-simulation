import subprocess

import pytest

from simulation.case import run_simulation as module
from simulation.runs import RunRequest, create_run, read_status, run_folder

BOUNDARY = """
5
(
    floor { type wall; nFaces 10; startFace 1; }
    supply_0 { type patch; nFaces 4; startFace 11; }
    outlet { type patch; nFaces 0; startFace 15; }
)
"""


def test_cores_for():
    assert module.cores_for(1_000, 8) == 1
    assert module.cores_for(43_000, 8) == 4
    assert module.cores_for(130_000, 8) == 8


def test_patch_sizes(tmp_path):
    path = tmp_path / "boundary"
    path.write_text(BOUNDARY)
    assert module.patch_sizes(path) == {"floor": 10, "supply_0": 4, "outlet": 0}


def test_last_iteration(tmp_path):
    log = tmp_path / "log"
    log.write_text("Time = 1\n...\nTime = 42\n\nExecutionTime = 1 s\n")
    assert module.last_iteration(log) == 42
    log.write_text("starting\n")
    assert module.last_iteration(log) == 0


def test_request_stop(tmp_path):
    (tmp_path / "system").mkdir()
    control = tmp_path / "system/controlDict"
    control.write_text("stopAt endTime;\n")
    module._request_stop(tmp_path)
    assert control.read_text() == "stopAt writeNow;\n"


def test_tool_failure_has_log_tail(tmp_path, monkeypatch):
    def fake_run(command, stdout, **_):
        stdout.write("lots of output\nFOAM FATAL ERROR: bad\n")
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    with pytest.raises(module.ToolError, match="FOAM FATAL ERROR"):
        module._tool(tmp_path, "blockMesh")


def test_failure_is_recorded_in_status(tmp_path, box_room, monkeypatch):
    def no_mesh(plan):
        raise ValueError("no mesh")

    monkeypatch.setattr(module, "_mesh", no_mesh)
    request = RunRequest(room=box_room, scenario=box_room.default_scenario())
    status = create_run(request, tmp_path)
    folder = run_folder(status.id, tmp_path)
    module.run_simulation(folder, cores=1)
    final = read_status(folder)
    assert final.state == "failed"
    assert final.error == "no mesh"


def test_missing_return_patch_is_reported(tmp_path, box_room, monkeypatch):
    from simulation.case.write_case import plan_case

    plan = plan_case(tmp_path, box_room, box_room.default_scenario(), "coarse")
    monkeypatch.setattr(module, "_tool", lambda *args: None)
    monkeypatch.setattr(module, "write_cell_sets", lambda plan: None)
    boundary = tmp_path / "constant/polyMesh/boundary"
    boundary.parent.mkdir(parents=True)
    boundary.write_text(BOUNDARY)
    with pytest.raises(ValueError, match=r"Return doesn.t touch a wall"):
        module._mesh(plan)


def test_memory_guard_refuses_an_oversized_run(tmp_path, box_room, monkeypatch):
    from simulation.case import resources

    monkeypatch.setattr(resources, "available_mb", lambda: 100.0)
    request = RunRequest(room=box_room, scenario=box_room.default_scenario())
    folder = run_folder(create_run(request, tmp_path).id, tmp_path)
    module.run_simulation(folder, cores=1)
    final = read_status(folder)
    assert final.state == "failed"
    assert "over 80 % of the 0.1 GB available" in final.error
    assert final.stages[0].name == "Planning"
    assert final.stages[0].peak_mb is not None  # memory is recorded either way


def test_a_tool_killed_for_memory_says_so_plainly(tmp_path, box_room, monkeypatch):
    def fake_run(command, stdout, **_):
        stdout.write(
            "mpirun noticed that process rank 0 exited on signal 9 (Killed).\n"
        )
        return subprocess.CompletedProcess(command, 137)

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    request = RunRequest(room=box_room, scenario=box_room.default_scenario())
    folder = run_folder(create_run(request, tmp_path).id, tmp_path)
    module.run_simulation(folder, cores=1)
    error = read_status(folder).error
    assert error.startswith("Ran out of memory while meshing (peak ")
    assert "Use a coarser mesh or a bigger machine" in error


def test_limited_cells_reads_the_last_iteration(tmp_path):
    from simulation.case.run_simulation import limited_cells

    log = tmp_path / "log.solver"
    log.write_text(
        "limitVelocity limitVelocity Limited 496 (0.17%) of cells, 16 (0.08%)\n"
        "Time = 2\nlimitVelocity limitVelocity Limited 0 (0%) of cells, 0 (0%)\n"
    )
    assert limited_cells(log) == 0
    log.write_text("Time = 1\n")
    assert limited_cells(log) == 0
    log.write_text("limitVelocity limitVelocity Limited 7 (0%) of cells\n")
    assert limited_cells(log) == 7


def test_solver_command_follows_the_cluster_settings(tmp_path, monkeypatch):
    from simulation.case.run_simulation import solver_command

    monkeypatch.delenv("SIMULATION_MPI_LAUNCHER", raising=False)
    monkeypatch.delenv("SIMULATION_TOOL_PREFIX", raising=False)
    assert solver_command(tmp_path, 4)[:3] == ["mpirun", "-np", "4"]
    monkeypatch.setenv("SIMULATION_MPI_LAUNCHER", "srun --mpi=pmix")
    monkeypatch.setenv("SIMULATION_TOOL_PREFIX", "apptainer exec s.sif /openfoam/run")
    command = solver_command(tmp_path, 128)
    assert command[:6] == [
        "srun",
        "--mpi=pmix",
        "apptainer",
        "exec",
        "s.sif",
        "/openfoam/run",
    ]
    assert command[-1] == "-parallel"


def test_restart_files_every_two_hours_in_hundreds(monkeypatch):
    from simulation.case.run_simulation import restart_every

    monkeypatch.delenv("SIMULATION_RESTART_SECONDS", raising=False)
    assert restart_every(1_000_000, 64) is None
    monkeypatch.setenv("SIMULATION_RESTART_SECONDS", "7200")
    # 11.5 M cells on 192 cores: 0.3 s an iteration, so about 24,000 apart.
    every = restart_every(11_500_000, 192)
    assert every % 100 == 0
    assert 23_000 < every < 25_000
    monkeypatch.setenv("SIMULATION_RESTART_SECONDS", "1")
    assert restart_every(10_000, 1) == 100


def test_latest_restart_needs_a_built_mesh(tmp_path):
    from simulation.case.run_simulation import latest_restart

    (tmp_path / "processor0/700").mkdir(parents=True)
    assert latest_restart(tmp_path) == 0
    (tmp_path / "constant/polyMesh").mkdir(parents=True)
    (tmp_path / "constant/polyMesh/boundary").write_text("")
    assert latest_restart(tmp_path) == 700


def test_cell_budget_and_node_memory(monkeypatch):
    from simulation.case.resources import MemoryGuardError, check_memory
    from simulation.case.run_simulation import cell_budget

    monkeypatch.delenv("SIMULATION_CELL_BUDGET", raising=False)
    assert cell_budget() == 3_000_000
    monkeypatch.setenv("SIMULATION_CELL_BUDGET", "50000000")
    assert cell_budget() == 50_000_000
    with pytest.raises(MemoryGuardError):  # about 141 GB on one 128 GB node
        check_memory(30_000_000, 192, available=128_000)
    monkeypatch.setenv("SIMULATION_NODES", "3")
    assert check_memory(30_000_000, 192, available=128_000) > 0
