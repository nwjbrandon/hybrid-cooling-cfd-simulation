from pathlib import Path

import pytest

from simulation.case.transient_doors import row_name
from simulation.checks import run_checks
from simulation.energy_balance import zone_energy_balance
from simulation.loads import resolve_loads
from simulation.room import polygon_area
from simulation.room_checks import check_room
from simulation.rooms import find_resolved
from simulation.route import Stop, air_volume_m3, read_route, ride


def test_vehicle_templates_load_cleanly():
    bus = find_resolved("city-bus")
    car = find_resolved("mrt-car")
    assert bus.room.kind == "bus"
    assert car.room.kind == "train_car"
    assert car.room.periodic
    assert not bus.room.periodic
    assert check_room(bus.room) == []
    assert check_room(car.room) == []
    assert bus.scenario.outdoor_air_fraction == 0.2  # [ZhangZ20bus]
    assert len([o for o in car.room.openings if o.name.startswith("Door left")]) == 4


def test_air_volume_is_section_times_length():
    room = find_resolved("city-bus").room
    assert air_volume_m3(room) == pytest.approx(polygon_area(room.section) * 12.1)
    assert polygon_area([(0, 0), (2, 0), (2, 1), (0, 1)]) == 2


def test_without_stops_the_car_holds_its_estimate():
    resolved = find_resolved("city-bus")
    result = ride(resolved.room, resolved.scenario, [Stop("Run", 0, 32, 600)])
    estimate = zone_energy_balance(resolve_loads(resolved.room, resolved.scenario))
    assert result.air_c[-1] == pytest.approx(estimate.room_c, abs=0.05)
    loads = resolve_loads(resolved.room, resolved.scenario)
    people = sum(p.co2_m3_s for p in loads.people) * 1e6
    steady = people / (loads.supply_flow_m3_s() * 0.2) + 420
    assert result.co2_ppm[-1] == pytest.approx(steady, rel=0.01)


def test_hot_platforms_warm_the_car_and_cool_ones_cool_it():
    resolved = find_resolved("mrt-car")
    doors = ("Door left 1", "Door left 2", "Door left 3", "Door left 4")
    hot = ride(
        resolved.room, resolved.scenario, [Stop("Elevated", 30, 32, 0, doors=doors)]
    )
    cool = ride(
        resolved.room, resolved.scenario, [Stop("Under", 30, 20, 0, doors=doors)]
    )
    start = hot.air_c[0]
    assert hot.air_c[-1] > start + 0.5
    assert cool.air_c[-1] < start
    shut = ride(resolved.room, resolved.scenario, [Stop("Shut", 30, 32, 0, doors=())])
    assert shut.air_c[-1] == pytest.approx(start, abs=0.01)


def test_route_files():
    name, stops = read_route(Path("rooms/routes/mrt-sample.yaml"))
    assert name == "MRT sample line"
    assert len(stops) == 6
    assert stops[0].platform_c == 25
    assert stops[2].platform_c == 32
    _, bus = read_route(Path("rooms/routes/bus-sample.yaml"))
    assert (bus[0].dwell_s, bus[0].travel_s) == (20, 120)  # [Ravindra20]


def test_vehicle_checks_use_the_neutral_temperature():
    summary = {
        "occupied": {
            "air_c": {"mean": 25},
            "speed_m_s": {"mean": 0.6},
            "pct_pmv_adjusted_within_0_5": 90,
        },
        "energy": {"error_pct": 0.1},
        "settled": True,
        "convergence": {},
        "cabin": {
            "kind": "bus",
            "seats": [{"operative_c": 24.0}, {"operative_c": 26.5}],
        },
    }
    checks = {c.name: c for c in run_checks(summary)}
    assert checks["Seat temperature"].status == "amber"
    assert "24.6" in checks["Seat temperature"].reason
    assert checks["Main air speed"].status == "amber"


def test_door_rows_keep_the_first_doors_names():
    assert row_name(0, 3) == "doorRow3"
    assert row_name(2, 0) == "door2Row0"
