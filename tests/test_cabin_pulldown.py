import numpy as np
import pytest

from simulation.cabin_pulldown import (
    BETA,
    NODES,
    CabinRow,
    Conditions,
    pca_needed,
    pulldown,
    snapshots,
)


def test_reproduces_the_papers_cool_down():
    """Part 14, A5: a 50 °C soak, 40 °C outside, 15 °C supply: below 25 °C after
    2,000 s, the floor still cooling at 4,000 s, the seat below body temperature
    [Zaparoli03]."""
    result = pulldown(Conditions())
    assert result.at("air", 2000) < 25
    assert 1500 <= result.cabin_below["25"] <= 2000
    floor = result.temperatures_c["floor"]
    assert floor[-1] < floor[-2]  # not settled at 4,000 s
    assert result.at("seat", 2000) < 37


def test_energy_is_conserved():
    row = CabinRow()
    case = Conditions()
    result = pulldown(case, row)
    t = np.array(result.times_s)
    temps = np.array([result.temperatures_c[n] for n in NODES])
    capacity = np.array(row.mass_kg) * np.array(row.cp_j_kg_k)
    capacity[1] *= row.passengers  # the seat node is each of the row's seats
    stored = capacity @ (temps[:, -1] - temps[:, 0])
    flow = row.passengers * row.flow_per_passenger_kg_s
    ua = row.ua
    t3, t6, t5 = temps[2], temps[5], temps[4]
    joint = (ua["39"] * t3 + ua["49"] * temps[3] + ua["69"] * t6) / (
        ua["39"] + ua["49"] + ua["69"]
    )
    gains = (
        flow * 1007.0 * (case.supply_c - t5)
        + ua["37"] * (case.outside_c - t3)
        + ua["67"] * (case.outside_c - t6)
        + case.sun_crown_w_m2 * BETA * row.crown_area_m2
        # The joints pass heat between walls; through joint 8 (38, 48, 68) and
        # joint 9 (39, 49, 69) at the same temperature they add up to zero.
        + 0 * joint
    )
    assert np.trapezoid(gains, t) == pytest.approx(stored, rel=0.01)


def test_pca_sizing_finds_the_warmest_supply_that_works():
    case = Conditions()
    supply = pca_needed(case, target_c=24.0, within_s=1800)
    assert supply is not None
    hit = pulldown(Conditions(supply_c=supply), end_s=1800).temperatures_c["air"][-1]
    miss = pulldown(Conditions(supply_c=supply + 0.5), end_s=1800).temperatures_c[
        "air"
    ][-1]
    assert hit <= 24.0 < miss
    # Too little air: at 1 g/s even -30 °C can't pull the cabin down in time.
    trickle = Conditions(flow_kg_s=0.001)
    assert pca_needed(trickle, target_c=26.7) is None


def test_people_make_it_warmer_and_snapshots_track_the_surfaces():
    empty = pulldown(Conditions()).at("air", 1800)
    full = pulldown(Conditions(people_w=75)).at("air", 1800)
    assert full > empty
    shots = snapshots(Conditions(), [0, 10, 30])
    assert [s["minute"] for s in shots] == [0, 10, 30]
    assert shots[1]["surface_heat_w_per_row"] > shots[2]["surface_heat_w_per_row"] > 0


def test_gate_scenarios_scale_the_row_to_the_cabin():
    from simulation.cabin_pulldown import gate_scenarios
    from simulation.rooms import find_resolved

    resolved = find_resolved("cabin-narrow-body")
    ((shot, scenario),) = gate_scenarios(
        resolved.room, resolved.scenario, Conditions(), [30]
    )
    # 24 seats at 0.012 kg/s of 15 °C air; the row's surface heat per seat times 24.
    assert scenario.supply_flow_m3_h == pytest.approx(
        24 * 0.012 / 1.2257 * 3600, rel=0.01
    )
    assert scenario.equipment_w == pytest.approx(
        shot["surface_heat_w_per_row"] / 4 * 24
    )
    assert scenario.people == 0
    assert scenario.cabin_pressure_kpa is None
