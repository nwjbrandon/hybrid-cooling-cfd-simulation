import numpy as np
import pytest

from simulation.case.volume_file import Volume
from simulation.validation import CASES, compare, read_measurements, sample


def _volume(u_of_z):
    x = np.linspace(0, 9, 10)
    y = np.linspace(0, 3, 4)
    z = np.linspace(0, 3, 31)
    zc = (z[1:] + z[:-1]) / 2
    nx, ny, nz = 9, 3, 30
    velocity = np.zeros((nx * ny * nz, 3))
    for k in range(nz):
        velocity[k * nx * ny : (k + 1) * nx * ny, 0] = u_of_z(zc[k])
    return Volume(x, y, z, np.full(nx * ny * nz, 20.0), velocity)


def test_sample_interpolates_between_centres():
    volume = _volume(lambda z: z)  # u = z
    values = sample(volume, np.array([[4.5, 1.5, 1.23], [4.5, 1.5, 2.9]]))
    assert values[:, 1] == pytest.approx([1.23, 2.9], abs=1e-9)


def test_measurements_are_complete():
    measured = read_measurements(CASES["v2_annex20"])
    assert {k: len(v) for k, v in measured.items()} == {
        "x=H": 25,
        "x=2H": 25,
        "y=h/2": 28,
        "y=H-h/2": 28,
    }
    assert measured["x=H"][0] == pytest.approx([0.0236, 0.7679])


def test_compare_scores_each_line():
    case = CASES["v2_annex20"]
    result = compare(case, _volume(lambda z: 0.0))
    assert set(result["lines"]) == {"x=H", "x=2H", "y=h/2", "y=H-h/2"}
    jet = result["lines"]["y=h/2"]
    measured = np.array(jet["measured"])
    assert jet["rms_error"] == pytest.approx(
        float(np.sqrt(np.mean(measured**2))), abs=1e-3
    )
    assert not result["passed"]
