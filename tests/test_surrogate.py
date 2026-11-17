import itertools

import numpy as np
import pytest

from simulation.case.volume_file import Volume
from simulation.surrogate import Surrogate, build, leave_one_out


def room(supply_c: float, flow: float) -> Volume:
    """A box whose stratification falls as the flow rises (not linear)."""
    x, y, z = np.linspace(0, 5, 11), np.linspace(0, 4, 9), np.linspace(0, 3, 7)
    zc = (z[1:] + z[:-1]) / 2
    temps = np.empty((6, 8, 10))
    for k in range(6):
        temps[k] = supply_c + 2000 / flow + (zc[k] ** 2) * 300 / flow
    temps[0, 0, 0] = np.nan
    return Volume(x, y, z, temps.ravel(), np.zeros((480, 3)))


SAMPLES = [
    ({"supply_c": s, "supply_flow_m3_h": f}, room(s, f))
    for s, f in itertools.product([14, 16, 18], [300, 450, 600])
]


def test_build_keeps_the_main_patterns():
    model = build(SAMPLES, ["supply_c", "supply_flow_m3_h"])
    assert 1 <= len(model.modes) <= 8
    assert model.energy >= 0.999
    # A training run comes back exactly.
    values, volume = SAMPLES[4]
    truth = volume.temperature_c[model.air]
    assert np.max(np.abs(model.predict(values) - truth)) < 1e-6


def test_inside_the_range_it_predicts_a_new_case_closely():
    model = build(SAMPLES, ["supply_c", "supply_flow_m3_h"])
    values = {"supply_c": 15.0, "supply_flow_m3_h": 380.0}
    truth = room(15.0, 380.0).temperature_c[model.air]
    assert model.in_range(values)
    # Three flows for a 1/flow response: about 0.2 K between them.
    assert np.sqrt(np.mean((model.predict(values) - truth) ** 2)) < 0.3
    assert not model.in_range({"supply_c": 12.0, "supply_flow_m3_h": 380.0})


def test_leave_one_out_scores_each_run():
    scores = leave_one_out(SAMPLES, ["supply_c", "supply_flow_m3_h"])
    assert len(scores) == len(SAMPLES)
    centre = next(s for s in scores if s["run"] == 4)
    assert centre["inside_range"]
    assert centre["rms_k"] < 0.3
    # On a full grid every left-out run's inputs are still inside the others'.
    assert all(s["inside_range"] for s in scores)


def test_save_and_load(tmp_path):
    model = build(SAMPLES, ["supply_c", "supply_flow_m3_h"], "box", "coarse")
    path = tmp_path / "s.npz"
    model.save(path)
    again = Surrogate.load(path)
    values = {"supply_c": 17.0, "supply_flow_m3_h": 500.0}
    assert again.inputs == model.inputs
    assert again.room_id == "box"
    assert np.allclose(again.predict(values), model.predict(values))
    volume = again.volume(values)
    assert np.isnan(volume.temperature_c[0])


def test_too_few_runs_are_refused():
    with pytest.raises(ValueError, match="need at least 4"):
        build(SAMPLES[:3], ["supply_c", "supply_flow_m3_h"])


def test_preview_for_the_estimate(tmp_path):
    from types import SimpleNamespace

    from simulation.surrogate import held_out, preview

    model = build(SAMPLES, ["supply_c", "supply_flow_m3_h"], "box", "coarse")
    model.held_out_k = held_out(leave_one_out(SAMPLES, model.inputs))
    shown = preview(model, SimpleNamespace(supply_c=16.0, supply_flow_m3_h=450.0))
    assert shown["runs"] == 9
    assert shown["inside_range"]
    assert shown["held_out_k"] is not None
    outside = preview(model, SimpleNamespace(supply_c=25.0, supply_flow_m3_h=450.0))
    assert not outside["inside_range"]
