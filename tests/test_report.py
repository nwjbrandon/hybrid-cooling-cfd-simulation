from pathlib import Path

import pytest

from simulation.report import build_report

FIXTURES = Path(__file__).parent / "fixtures" / "runs"


@pytest.mark.parametrize("run", sorted(p.name for p in FIXTURES.iterdir()))
def test_report_renders_for_an_old_run(run):
    page = build_report(FIXTURES / run)
    for heading in ("Question and answer", "Inputs", "Method", "Results", "Checks"):
        assert heading in page
    assert "data:image/png;base64," in page
    assert "buoyantBoussinesqSimpleFoam" in page
    assert "Run quality" in page  # checks worked out for runs without them


def test_report_needs_results(tmp_path, box_room):
    from simulation.runs import RunRequest, create_run, run_folder

    status = create_run(
        RunRequest(room=box_room, scenario=box_room.default_scenario()), tmp_path
    )
    with pytest.raises(ValueError, match="no results"):
        build_report(run_folder(status.id, tmp_path))
