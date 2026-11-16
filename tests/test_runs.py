import pytest

from simulation.rooms import parse_room
from simulation.runs import (
    FORMAT_VERSION,
    RunRequest,
    begin_stage,
    create_run,
    delete_run,
    finish_stages,
    list_runs,
    read_format_version,
    read_request,
    read_status,
    run_folder,
    update_status,
)


@pytest.fixture
def request_(box_room):
    return RunRequest(room=box_room, scenario=box_room.default_scenario())


def test_create_and_read(tmp_path, request_):
    status = create_run(request_, tmp_path)
    folder = run_folder(status.id, tmp_path)
    assert read_status(folder).state == "queued"
    assert read_request(folder).room.id == "box"


def test_update_stamps_finished(tmp_path, request_):
    folder = run_folder(create_run(request_, tmp_path).id, tmp_path)
    assert update_status(folder, state="running").finished_at is None
    assert update_status(folder, state="failed", error="x").finished_at is not None


def test_list_newest_first_and_delete(tmp_path, request_):
    first = create_run(request_, tmp_path)
    second = create_run(request_, tmp_path)
    update_status(run_folder(second.id, tmp_path), created_at="2999-01-01T00:00:00")
    assert [s.id for s in list_runs(tmp_path)] == [second.id, first.id]
    delete_run(first.id, tmp_path)
    assert [s.id for s in list_runs(tmp_path)] == [second.id]


def test_run_folder_rejects_unknown_and_paths(tmp_path):
    with pytest.raises(KeyError):
        run_folder("missing", tmp_path)
    with pytest.raises(KeyError):
        run_folder("../etc", tmp_path)


def test_list_runs_without_folder(tmp_path):
    assert list_runs(tmp_path / "none") == []


def test_command_line_runs_start_running(tmp_path, request_):
    status = create_run(request_, tmp_path, state="running")
    assert read_status(run_folder(status.id, tmp_path)).state == "running"


def test_stages(tmp_path, request_):
    folder = run_folder(create_run(request_, tmp_path).id, tmp_path)
    begin_stage(folder, "Planning", state="running")
    begin_stage(folder, "Solving")
    stages = read_status(folder).stages
    assert [s.name for s in stages] == ["Planning", "Solving"]
    assert stages[0].finished_at is not None
    assert stages[1].finished_at is None
    final = finish_stages(folder, state="succeeded")
    assert all(s.finished_at for s in final.stages)
    assert final.stage == "Solving"


def test_new_runs_record_format_and_readable_room(tmp_path, request_):
    folder = run_folder(create_run(request_, tmp_path).id, tmp_path)
    assert read_format_version(folder) == FORMAT_VERSION
    assert parse_room((folder / "room.yaml").read_text()) == request_.room


def test_folders_without_format_file_are_version_1(tmp_path, request_):
    folder = run_folder(create_run(request_, tmp_path).id, tmp_path)
    (folder / "format.json").unlink()
    assert read_format_version(folder) == 1
