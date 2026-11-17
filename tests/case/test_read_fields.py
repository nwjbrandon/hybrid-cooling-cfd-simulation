import numpy as np
import pytest

from simulation.case.read_fields import (
    latest_time_dir,
    read_internal_field,
    read_outlet_history,
)

SCALAR = """FoamFile { class volScalarField; }
dimensions [0 0 0 1 0 0 0];
internalField   nonuniform List<scalar>
3
(
290.1
291.2
292.3
)
;
boundaryField { }
"""
VECTOR = """internalField   nonuniform List<vector>
2
(
(0.1 0 -1e-3)
(1 2 3)
)
;
boundaryField { }
"""


def test_scalar_and_vector(tmp_path):
    (tmp_path / "T").write_text(SCALAR)
    (tmp_path / "U").write_text(VECTOR)
    temperature = read_internal_field(tmp_path / "T", 3)
    assert temperature == pytest.approx([290.1, 291.2, 292.3])
    assert read_internal_field(tmp_path / "U", 2)[0] == pytest.approx([0.1, 0, -1e-3])


def test_uniform(tmp_path):
    (tmp_path / "p").write_text("internalField   uniform 0;\nboundaryField {}\n")
    (tmp_path / "U").write_text("internalField   uniform (1 0 0);\nboundaryField {}\n")
    assert read_internal_field(tmp_path / "p", 4).tolist() == [0, 0, 0, 0]
    assert read_internal_field(tmp_path / "U", 2).shape == (2, 3)


def test_wrong_count_raises(tmp_path):
    (tmp_path / "T").write_text(SCALAR)
    with pytest.raises(ValueError, match="expected 4"):
        read_internal_field(tmp_path / "T", 4)


def test_latest_time_and_history(tmp_path):
    for name in ("0", "100", "2500", "system"):
        (tmp_path / name).mkdir()
    assert latest_time_dir(tmp_path).name == "2500"
    out = tmp_path / "postProcessing/outletT/0"
    out.mkdir(parents=True)
    (out / "surfaceFieldValue.dat").write_text("# Time T\n10\t295.1\n20\t295.3\n")
    expected = np.array([[10, 295.1], [20, 295.3]])
    assert read_outlet_history(tmp_path) == pytest.approx(expected)


def test_surface_history_follows_restart_folders_in_order(tmp_path):
    from simulation.case.read_fields import read_surface_history

    for start, rows in (
        ("0", "10 1\n20 2\n"),
        ("300", "310 3\n"),
        ("1000", "1010 4\n"),
    ):
        folder = tmp_path / f"postProcessing/outletT/{start}"
        folder.mkdir(parents=True)
        (folder / "surfaceFieldValue.dat").write_text("# Time value\n" + rows)
    history = read_surface_history(tmp_path, "outletT")
    assert history[:, 0].tolist() == [10, 20, 310, 1010]
