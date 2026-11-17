import pytest

from simulation.case.transient_doors import RAMP, _row_history, segments


def test_segments_alternate_shut_and_open():
    assert segments(8, 12, 2, 30) == [
        (0.0, 30, False),
        (30, 38, True),
        (38, 50, False),
        (50, 58, True),
        (58, 70, False),
    ]


def test_ramps_become_constants():
    text = "explicit table ((0 (0 0 0)) (300 (1 2 3))); s table ((0 0) (300 5.5e-3));"
    assert RAMP.sub(r"constant \1", text) == (
        "explicit constant (1 2 3); s constant 5.5e-3;"
    )


def test_row_history_reads_every_segment(tmp_path):
    folder = tmp_path / "doorRow0" / "30.1"
    folder.mkdir(parents=True)
    (folder / "surfaceFieldValue.dat").write_text("# Time sum(phi)\n30.2 0.1\n31 0.2\n")
    (folder / "surfaceFieldValue_30.1.dat").write_text("# Time\n50.1 -0.3\n")
    rows = _row_history(tmp_path / "doorRow0")
    assert rows[:, 0].tolist() == [30.2, 31.0, 50.1]
    assert rows[-1, 1] == pytest.approx(-0.3)


def test_a_used_case_folder_is_refused(tmp_path, box_room):
    from simulation.case.transient_doors import run_door_cycles

    (tmp_path / "old").write_text("x")
    with pytest.raises(ValueError, match="isn't empty"):
        run_door_cycles(tmp_path, box_room, box_room.default_scenario(), "D", 1, 1, 1)
