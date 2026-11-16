import gzip

import numpy as np
import pytest

from simulation.case.volume_file import Volume, read_volume, write_volume


def _volume(n=(3, 2, 2)):
    nx, ny, nz = n
    cells = nx * ny * nz
    temperature = np.linspace(15, 35, cells)
    temperature[1] = np.nan
    velocity = np.column_stack([np.linspace(-2, 2, cells)] * 3)
    velocity[1] = np.nan
    return Volume(
        x=np.linspace(0, 3, nx + 1),
        y=np.array([0, 0.4, 1.0]),
        z=np.array([0, 1.2, 2.8]),
        temperature_c=temperature,
        velocity=velocity,
        iteration=125,
    )


def test_round_trip_keeps_temperature_to_hundredths(tmp_path):
    path = tmp_path / "v.vol.bin.gz"
    original = _volume()
    write_volume(path, original)
    back = read_volume(path)
    assert back.shape == (3, 2, 2)
    assert back.iteration == 125
    assert back.y == pytest.approx(original.y)
    finite = np.isfinite(original.temperature_c)
    assert np.isnan(back.temperature_c[1])
    error = np.abs(back.temperature_c[finite] - original.temperature_c[finite])
    assert error.max() < 0.01  # float16 offset from 25 °C, over 15 to 35 °C
    assert np.abs(back.velocity[finite] - original.velocity[finite]).max() < 0.002


def test_rejects_other_files(tmp_path):
    path = tmp_path / "x.gz"
    path.write_bytes(gzip.compress(b"nope"))
    with pytest.raises(ValueError, match="isn't a volume file"):
        read_volume(path)
