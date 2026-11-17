import numpy as np
import pytest

from simulation.calibration import (
    Parameter,
    Sensor,
    calibrate,
    compare,
    read_sensors,
    rms,
    sample,
    scenario_text,
)
from simulation.case.volume_file import Volume


def room_volume(supply_c: float, gains_w: float = 2000.0) -> Volume:
    """A 5 x 4 x 3 m box: warmer up high, warmer with a warmer supply and gains."""
    x, y, z = np.linspace(0, 5, 11), np.linspace(0, 4, 9), np.linspace(0, 3, 7)
    nx, ny, nz = 10, 8, 6
    zc = (z[1:] + z[:-1]) / 2
    xc = (x[1:] + x[:-1]) / 2
    temps = np.empty((nz, ny, nx))
    for k in range(nz):
        temps[k] = 18 + 0.8 * (supply_c - 14) + 0.6 * zc[k] + gains_w / 4000
        temps[k] += 0.1 * xc[None, :]
    temps[0, 0, 0] = np.nan  # a solid cell
    velocity = np.zeros((nx * ny * nz, 3))
    velocity[:, 0] = 0.2
    return Volume(x, y, z, temps.ravel(), velocity)


SENSORS = [(1.2, 1.0, 1.1), (3.7, 2.2, 0.6), (2.5, 3.1, 1.7), (4.6, 0.4, 2.4)]


def readings(supply_c: float, gains_w: float = 2000.0) -> list[Sensor]:
    volume = room_volume(supply_c, gains_w)
    return [Sensor(f"S{i}", p, sample(volume, p)[0]) for i, p in enumerate(SENSORS, 1)]


def test_read_sensors_averages_each_logger():
    text = """time,sensor,x,y,z,T,speed
0,A,1,1,1.1,24.0,0.10
60,A,1,1,1.1,24.4,0.14
0,B,3,2,1.1,25.0,
"""
    a, b = read_sensors(text)
    assert a.name == "A"
    assert a.readings == 2
    assert a.temperature_c == pytest.approx(24.2)
    assert a.speed_m_s == pytest.approx(0.12)
    assert b.speed_m_s is None
    with pytest.raises(ValueError, match="missing columns: t"):
        read_sensors("x,y,z\n1,2,3\n")


def test_sample_takes_the_nearest_air_cell():
    volume = room_volume(16)
    inside, speed = sample(volume, (0.1, 0.1, 0.1))  # the solid corner cell
    assert not np.isnan(inside)
    assert speed == pytest.approx(0.2)


def test_compare_reports_each_sensor():
    rows = compare(readings(16), room_volume(17))
    assert all(r["error_k"] == pytest.approx(0.8, abs=0.01) for r in rows)
    assert rms(rows) == pytest.approx(0.8, abs=0.01)


def test_calibration_recovers_a_known_supply_temperature():
    """Part 09's test: synthetic sensors from a 18.3 °C supply, started at 16."""
    truth = readings(18.3)
    result = calibrate(
        truth,
        [Parameter("supply_c", 16.0, 1.0, 12, 22)],
        lambda values: room_volume(values["supply_c"]),
    )
    assert result.values["supply_c"] == pytest.approx(18.3, abs=0.01)
    assert result.errors_k[0] > 1.5
    assert result.errors_k[-1] < 0.01
    assert result.runs <= 6


def test_inputs_that_act_alike_fit_but_dont_separate():
    """Gains and supply both shift the whole room: the fit is good, the split
    isn't determined (sensors can't tell them apart, so tune one at a time)."""
    truth = readings(17.0, gains_w=3000)
    result = calibrate(
        truth,
        [
            Parameter("supply_c", 15.0, 0.5, 12, 22),
            Parameter("equipment_w", 2000.0, 200.0, 0, 5000),
        ],
        lambda v: room_volume(v["supply_c"], v["equipment_w"]),
    )
    assert result.errors_k[-1] < 0.05


def test_bounds_hold():
    result = calibrate(
        readings(18.3),
        [Parameter("supply_c", 16.0, 1.0, 12, 17)],
        lambda values: room_volume(values["supply_c"]),
    )
    assert result.values["supply_c"] == 17


def test_scenario_text_names_the_dataset():
    line = scenario_text("calibrated", {"supply_c": 18.3}, "loggers-may.csv")
    assert line.startswith("  calibrated: {supply_c: 18.3}  # calibrated to loggers")
