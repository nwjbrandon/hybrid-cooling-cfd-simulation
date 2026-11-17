from pathlib import Path

import ezdxf
import pytest

from simulation.import_dxf import (
    DxfImportError,
    build_room,
    import_dxf,
    read_device_list,
    read_plan,
)
from simulation.room_source import resolve_text

SAMPLE = (
    Path(__file__).resolve().parent.parent / "rooms" / "plans" / "sample-office.dxf"
)


def _room(text: str):
    return resolve_text(text).room


def test_sample_plan_becomes_the_expected_room():
    room = _room(import_dxf(SAMPLE, room_id="sample", name="Sample", height_m=3))
    assert room.footprint == [(0, 0), (20, 0), (20, 12), (6, 12), (6, 9), (0, 9)]
    assert len(room.supplies) == 8
    assert {s.model for s in room.supplies} == {"titus-tms-600"}
    assert room.supplies[0].name == "Diffuser 1"
    assert room.supplies[0].flow_m3_h == 320
    assert room.supplies[0].kind == "ceiling_4way"  # from the library
    assert [r.centre for r in room.returns] == [(10, 11.4, 3), (19.4, 1, 3)]
    columns = [o for o in room.obstacles if o.name.startswith("Column")]
    assert len(columns) == 2
    assert columns[0].bounds()[1][2] == 3  # full height
    assert columns[0].centre[:2] == pytest.approx((7, 6))
    counter = next(o for o in room.obstacles if o.name == "Obstacle 1")
    assert counter.polygon == [(1, 1), (4, 1), (4, 1.8), (1, 1.8)]
    assert counter.z_m == (0, 1.1)
    (door,) = room.openings
    assert door.centre == (15.9, 0, 1.05)
    assert door.size == (1.8, 0, 2.1)
    assert room.opening_edge(door) == 0


def test_device_list_overrides_and_adds(tmp_path):
    devices = tmp_path / "devices.csv"
    devices.write_text(
        "name,kind,x,y,z,model,flow_m3_h\n"
        "Diffuser 1,supply,3.5,3,,,500\n"
        "Wall grille,return,0,4,2.5,,\n"
    )
    room = _room(
        import_dxf(SAMPLE, room_id="s", name="S", height_m=3, device_list=devices)
    )
    first = next(s for s in room.supplies if s.name == "Diffuser 1")
    assert first.flow_m3_h == 500
    assert first.model is None  # the list's row replaces the drawing's
    grille = next(r for r in room.returns if r.name == "Wall grille")
    assert grille.centre == (0, 4, 2.5)


def test_device_list_needs_kind_and_name():
    with pytest.raises(DxfImportError, match="line 2"):
        read_device_list("name,kind,x,y\nA,fan,1,1\n")


def _drawing(units: int = 6):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = units
    return doc


def test_metres_and_custom_layer_names_and_voids():
    doc = _drawing(units=6)
    msp = doc.modelspace()
    msp.add_lwpolyline(
        [(5, 5), (15, 5), (15, 13), (5, 13)], close=True, dxfattribs={"layer": "A-AREA"}
    )
    msp.add_lwpolyline(
        [(8, 8), (10, 8), (10, 10), (8, 10)], close=True, dxfattribs={"layer": "VOIDS"}
    )
    msp.add_point((7, 7), dxfattribs={"layer": "SUPPLIES"})
    msp.add_circle((13, 11), 0.2, dxfattribs={"layer": "RETURNS"})
    msp.add_text("ignored", dxfattribs={"layer": "SUPPLIES"})
    plan = read_plan(doc, {"room": "a-area"})
    assert plan.footprint == [(0, 0), (10, 0), (10, 8), (0, 8)]
    assert plan.voids == [[(3, 3), (5, 3), (5, 5), (3, 5)]]
    assert any("TEXT" in s for s in plan.skipped)
    data = build_room(plan, room_id="v", name="V", height_m=7, level_z_m=3.5)
    assert data["levels"][0]["voids"] == [[[3, 3], [5, 3], [5, 5], [3, 5]]]
    assert data["supplies"][0]["centre"] == [2, 2, 7]
    assert data["supplies"][0]["flow_m3_h"] == 300  # a default to review


def test_needs_one_outline_and_devices():
    doc = _drawing()
    with pytest.raises(DxfImportError, match="exactly one closed outline"):
        read_plan(doc)
    doc.modelspace().add_lwpolyline(
        [(0, 0), (4000, 0), (4000, 3000)], close=True, dxfattribs={"layer": "ROOM"}
    )
    with pytest.raises(DxfImportError, match="at least one supply"):
        build_room(read_plan(doc), room_id="x", name="X", height_m=3)


def test_unreadable_file(tmp_path):
    bad = tmp_path / "bad.dxf"
    bad.write_text("not a drawing")
    with pytest.raises(DxfImportError, match=r"can't read bad\.dxf"):
        import_dxf(bad, room_id="x", name="X", height_m=3)
