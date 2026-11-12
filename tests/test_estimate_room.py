from simulation.estimate_room import _verdict, estimate_room


def test_estimate_has_gains_and_both_pmvs(box_room):
    estimate = estimate_room(box_room, box_room.default_scenario())
    assert set(estimate.gains_w) == {"people", "lights", "equipment", "fan", "envelope"}
    assert estimate.pmv_fans is not None
    assert estimate.pmv_fans < estimate.pmv_still


def test_no_fans_has_no_fan_pmv(box_room):
    scenario = box_room.default_scenario().model_copy(update={"fans_on": 0})
    assert estimate_room(box_room, scenario).pmv_fans is None


def test_verdicts():
    assert _verdict(27, 0).startswith("Too warm: the supply")
    assert _verdict(20, -1.5).startswith("Too cool")
    assert _verdict(22, -0.7).startswith("Cool")
    assert _verdict(25, 1.2) == "Too warm for comfort"
    assert _verdict(25, 0.7) == "Slightly warm"
    assert _verdict(24, 0) == "Comfortable"
