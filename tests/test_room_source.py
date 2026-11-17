import textwrap

import pytest

from simulation.room_source import ROOMS_DIR, RoomFileError, resolve_file, resolve_text

BASE = """\
id: base
name: Base
vars: {width: 6, depth: 4, height: 3}
footprint: [[0, 0], ["${width}", 0], ["${width}", "${depth}"], [0, "${depth}"]]
height_m: ${height}
supplies:
  - pattern:
      grid: [2, 1]
      spacing: ["${width / 2}", 1]
      origin: ["${width / 4}", 2, "${height}"]
    item: {name: Diffuser, size: [0.6, 0.6, 0], flow_m3_h: 300}
returns:
  - {name: Return, centre: [5, 3, "${height}"], size: [0.6, 0.6, 0]}
fans:
  - {name: Fan, centre: [3, 2, 2.6], diameter_m: 0.4, flow_m3_h: 900}
obstacles:
  - pattern: {line: 2, spacing: 2, origin: [2, 2, 0.375]}
    item: {name: Desk, size: [1, 1, 0.75]}
heat_sources:
  - {name: Lights, kind: lights, centre: [3, 2, 2.9], size: [4, 2, 0.1], watts: 200}
rh_pct: 55
"""


@pytest.fixture
def library(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "base.yaml").write_text(BASE)
    return tmp_path


def resolve(library, text, name="room.yaml"):
    path = library / name
    path.write_text(textwrap.dedent(text))
    return resolve_file(path, library=library)


def test_template_resolves_vars_and_patterns(library):
    room = resolve_file(library / "templates" / "base.yaml", library=library).room
    assert room.footprint[2] == (6, 4)
    assert [s.name for s in room.supplies] == ["Diffuser 1-1", "Diffuser 2-1"]
    assert [s.centre for s in room.supplies] == [(1.5, 2, 3), (4.5, 2, 3)]
    assert [o.name for o in room.obstacles] == ["Desk 1", "Desk 2"]


def test_extends_merges_maps_and_overrides_vars(library):
    room = resolve(
        library,
        """\
        extends: templates/base.yaml
        id: child
        name: Child
        vars: {width: 10}
        """,
    ).room
    assert room.id == "child"
    assert room.footprint[1] == (10, 0)
    assert room.supplies[1].centre == (7.5, 2, 3)
    assert room.rh_pct == 55


def test_lists_replace_add_remove_and_set(library):
    room = resolve(
        library,
        """\
        extends: templates/base.yaml
        id: child
        name: Child
        returns:
          - {name: New return, centre: [1, 1, 3], size: [0.5, 0.5, 0]}
        obstacles:
          remove: [Desk 2]
          set: {Desk 1: {size: [2, 1, 0.75]}}
          add:
            - {name: Cabinet, centre: [5, 1, 0.5], size: [0.5, 0.5, 1]}
        supplies:
          set: {Diffuser 2-1: {flow_m3_h: 500}}
        """,
    ).room
    assert [r.name for r in room.returns] == ["New return"]
    assert [o.name for o in room.obstacles] == ["Desk 1", "Cabinet"]
    assert room.obstacles[0].size == (2, 1, 0.75)
    assert [s.flow_m3_h for s in room.supplies] == [300, 500]


def test_null_and_top_level_remove_delete_keys(library):
    room = resolve(
        library,
        """\
        extends: templates/base.yaml
        id: child
        name: Child
        remove: [fans]
        rh_pct: null
        """,
    ).room
    assert room.fans == []
    assert room.rh_pct == 60  # the model's default


def test_unknown_name_in_remove_points_at_the_line(library):
    with pytest.raises(RoomFileError) as caught:
        resolve(
            library,
            """\
            extends: templates/base.yaml
            id: child
            name: Child
            obstacles:
              remove: [Desk 9]
            """,
        )
    (problem,) = caught.value.problems
    assert "Desk 9" in problem["message"]
    assert (problem["file"], problem["line"]) == ("room.yaml", 4)


def test_errors_inside_a_template_name_the_template(library):
    (library / "templates" / "broken.yaml").write_text(
        BASE.replace("flow_m3_h: 300", "flow_m3_h: -1")
    )
    with pytest.raises(RoomFileError) as caught:
        resolve(library, "extends: templates/broken.yaml\nid: c\nname: C\n")
    problems = caught.value.problems
    assert [p["path"] for p in problems] == [
        ["supplies", 0, "flow_m3_h"],
        ["supplies", 1, "flow_m3_h"],
    ]
    for problem in problems:  # both copies point at the pattern item that made them
        assert (problem["file"], problem["line"]) == ("templates/broken.yaml", 7)


def test_cycles_depth_and_escapes_are_refused(library):
    (library / "a.yaml").write_text("extends: b.yaml\n")
    (library / "b.yaml").write_text("extends: a.yaml\n")
    with pytest.raises(RoomFileError, match="loop"):
        resolve_file(library / "a.yaml", library=library)
    for n in range(7):
        (library / f"d{n}.yaml").write_text(f"extends: d{n + 1}.yaml\n")
    (library / "d7.yaml").write_text(BASE)
    with pytest.raises(RoomFileError, match="deep"):
        resolve_file(library / "d0.yaml", library=library)
    with pytest.raises(RoomFileError, match="outside the room library"):
        resolve(library, "extends: ../../etc/passwd\n")
    with pytest.raises(RoomFileError, match="not found"):
        resolve(library, "extends: templates/missing.yaml\n")


def test_expressions_that_arent_arithmetic_are_refused_with_position(library):
    with pytest.raises(RoomFileError) as caught:
        resolve(
            library,
            """\
            extends: templates/base.yaml
            id: child
            name: Child
            height_m: ${__import__('os').getcwd()}
            """,
        )
    (problem,) = caught.value.problems
    assert problem["line"] == 4
    with pytest.raises(RoomFileError, match="unknown variable"):
        resolve(library, 'extends: templates/base.yaml\nvars: {width: "${nope}"}\n')
    with pytest.raises(RoomFileError, match="must be a number"):
        resolve(library, "extends: templates/base.yaml\nvars: {width: nope}\n")


def test_vars_can_use_other_vars_in_any_order(library):
    room = resolve(
        library,
        """\
        extends: templates/base.yaml
        id: child
        name: Child
        vars: {width: "${bay * 3}", bay: 3}
        """,
    ).room
    assert room.footprint[1] == (9, 0)


def test_scenarios_default_and_named(library):
    resolved = resolve(
        library,
        """\
        extends: templates/base.yaml
        id: child
        name: Child
        scenario: {supply_c: 16, people: 4}
        scenarios:
          no-fans: {fans_on: 0}
          busy: {people: 8}
          fewer-desks: {room: {obstacles: {remove: [Desk 1]}}}
        """,
    )
    assert resolved.scenario.supply_c == 16
    assert resolved.scenario.supply_flow_m3_h == 600
    no_fans = resolved.find_scenario("no-fans")
    assert no_fans.scenario.fans_on == 0
    assert no_fans.scenario.supply_c == 16
    assert no_fans.room is None
    assert resolved.find_scenario("busy").scenario.people == 8
    fewer = resolved.find_scenario("fewer-desks")
    assert [o.name for o in fewer.room.obstacles] == ["Desk 2"]
    assert len(resolved.room.obstacles) == 2


def test_unknown_scenario_field_is_an_error(library):
    with pytest.raises(RoomFileError) as caught:
        resolve(
            library,
            "extends: templates/base.yaml\nscenarios:\n  x: {fans_onn: 0}\n",
        )
    (problem,) = caught.value.problems
    assert "fans_onn" in problem["message"]
    assert problem["line"] == 3


def test_text_without_a_file_has_positions_without_a_file_name():
    with pytest.raises(RoomFileError) as caught:
        resolve_text("id: x\nname: X\nheight_m: 1\n")
    assert all(p["file"] is None for p in caught.value.problems)
    assert any(p["line"] == 3 for p in caught.value.problems)


def test_matrix_expands_to_every_combination():
    text = (ROOMS_DIR / "office-level-6.yaml").read_text() + (
        "\nmatrix: {supply_flow_m3_h: [1800, 2780], fans_on: [0, 4]}\n"
    )
    resolved = resolve_text(text)
    names = [s.name for s in resolved.scenarios]
    assert "supply_flow_m3_h=1800, fans_on=0" in names
    matrix = [s for s in resolved.scenarios if "=" in s.name]
    assert len(matrix) == 4
    one = resolved.find_scenario("supply_flow_m3_h=1800, fans_on=4").scenario
    assert one.supply_flow_m3_h == 1800
    assert one.fans_on == 4


def test_matrix_must_be_lists():
    text = (ROOMS_DIR / "office-level-6.yaml").read_text() + "\nmatrix: {fans_on: 4}\n"
    with pytest.raises(RoomFileError, match="list of values"):
        resolve_text(text)


COMPONENT_ROOM = """
id: c
name: C
footprint: [[0, 0], [12, 0], [12, 8], [0, 8]]
height_m: 3
supplies: [{name: S, centre: [6, 4, 3], size: [0.6, 0.6, 0], flow_m3_h: 800}]
returns: [{name: R, centre: [1, 1, 3], size: [0.6, 0.6, 0]}]
components:
  - {model: desk-cluster-6, name: Team A, at: [3, 4]}
  - {model: rack-row-10, name: Row 1, at: [8, 4], rotate: 90}
"""


def test_components_become_ordinary_items():
    room = resolve_text(COMPONENT_ROOM).room
    assert [o.name for o in room.obstacles] == ["Team A Desks", "Row 1 Racks"]
    assert room.people[0].name == "Team A People"
    assert room.people[0].centre == (3, 4, 0.6)
    racks = room.obstacles[1]
    assert racks.size == (1.0, 6.0, 2.0)  # turned a quarter
    assert len(room.fans) == 10
    assert room.fans[0].direction == (-1.0, 0.0, 0.0)


def test_component_rotation_must_be_quarter_turns():
    with pytest.raises(RoomFileError, match="multiple of 90"):
        resolve_text(COMPONENT_ROOM.replace("rotate: 90", "rotate: 45"))
    with pytest.raises(RoomFileError, match="No component model"):
        resolve_text(COMPONENT_ROOM.replace("desk-cluster-6", "nope"))
