import pytest

from simulation.checks import overall, run_checks


def summary(**update) -> dict:
    base = {
        "occupied": {
            "air_c": {"min": 22.0, "mean": 24.0, "max": 25.0},
            "pmv_ashrae": {"pct_within_0_5": 95.0, "pct_out_of_range": 0.0},
        },
        "energy": {"error_pct": 0.4},
        "settled": True,
        "convergence": {"averaged": False},
        "comfort": {"fans_controlled": True},
    }
    return base | update


def by_kind(checks, kind):
    return [c for c in checks if c.kind == kind]


def test_all_green():
    checks = run_checks(summary())
    assert [c.status for c in checks] == ["green", "green"]
    assert overall(checks) == "green"


@pytest.mark.parametrize(
    ("within", "out", "status"),
    [(95, 0, "green"), (85, 0, "amber"), (70, 0, "red"), (72, 20, "green")],
)
def test_zone_counts_only_valid_cells(within, out, status):
    occupied = {
        "air_c": {"mean": 24.0},
        "pmv_ashrae": {"pct_within_0_5": within, "pct_out_of_range": out},
    }
    (zone,) = by_kind(run_checks(summary(occupied=occupied)), "zone")
    assert zone.status == status


def test_zone_above_26_is_red():
    occupied = {"air_c": {"mean": 26.4}, "pmv_ashrae": {"pct_within_0_5": 99}}
    (zone,) = by_kind(run_checks(summary(occupied=occupied)), "zone")
    assert zone.status == "red"
    assert "above 26" in zone.reason


def test_diffusers_by_draught_and_dumping():
    devices = {
        "supplies": [
            {"name": "A", "draught_max_pct": 12.0, "dumping": False},
            {"name": "B", "draught_max_pct": 25.0, "dumping": False},
            {"name": "C", "draught_max_pct": 35.0, "dumping": False},
            {"name": "D", "draught_max_pct": 5.0, "dumping": True, "dumping_pct": 18},
        ]
    }
    checks = by_kind(run_checks(summary(devices=devices)), "diffuser")
    assert [c.status for c in checks] == ["green", "amber", "red", "red"]
    assert "dumping" in checks[3].reason


def test_fan_fast_without_control_is_amber():
    fan = {"name": "F", "speed_max_m_s": 1.2, "pct_within_0_5": 60.0}
    devices = {"fans": [fan]}
    controlled = by_kind(run_checks(summary(devices=devices)), "fan")[0]
    assert controlled.status == "green"
    uncontrolled = run_checks(
        summary(devices=devices, comfort={"fans_controlled": False})
    )
    assert by_kind(uncontrolled, "fan")[0].status == "amber"


def test_opening_bringing_in_more_than_spare_is_red():
    openings = [{"name": "Door", "heat_w": -1500.0}]
    tight = run_checks(summary(openings=openings, estimate={"spare_w": 1000.0}))
    roomy = run_checks(summary(openings=openings, estimate={"spare_w": 3000.0}))
    assert by_kind(tight, "opening")[0].status == "red"
    assert by_kind(roomy, "opening")[0].status == "green"


@pytest.mark.parametrize(
    ("settled", "averaged", "energy", "status"),
    [
        (True, False, 0.5, "green"),
        (True, True, 0.5, "amber"),
        (True, False, 2.0, "amber"),
        (False, False, 0.5, "red"),
        (True, False, 6.0, "red"),
    ],
)
def test_run_quality(settled, averaged, energy, status):
    s = summary(
        settled=settled,
        convergence={"averaged": averaged},
        energy={"error_pct": energy},
    )
    assert by_kind(run_checks(s), "run")[0].status == status


def test_a_run_still_held_by_the_speed_limit_is_red():
    s = summary(
        settled=True,
        convergence={"averaged": False, "speed_limited_cells": 12},
        energy={"error_pct": 0.2},
    )
    check = by_kind(run_checks(s), "run")[0]
    assert check.status == "red"
    assert "12 cells" in check.reason
