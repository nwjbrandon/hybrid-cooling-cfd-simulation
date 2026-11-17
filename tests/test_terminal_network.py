import time
from pathlib import Path

import numpy as np
import pytest

from simulation.constants import AIR_CP_J_KG_K, AIR_DENSITY_KG_M3, GRAVITY_M_S2
from simulation.openings import buoyancy_exchange_m3_s, pressure_flow_m3_s
from simulation.terminal import load_terminal
from simulation.terminal_network import (
    DrillResult,
    Network,
    density_ratio,
    occupied_top_m,
    solve_network,
)


def room_text(
    room_id: str,
    width: float = 10,
    depth: float = 10,
    height: float = 3,
    supply_c: float = 16,
    flow: float = 1000,
    watts: float = 2000,
    openings: str = "",
    supply_z: float | None = None,
    returns_z: float | None = None,
) -> str:
    """Return a plain box room: one diffuser, one return, a heat source."""
    sz = height if supply_z is None else supply_z
    rz = height if returns_z is None else returns_z
    return f"""
id: {room_id}
name: {room_id}
footprint: [[0, 0], [{width}, 0], [{width}, {depth}], [0, {depth}]]
height_m: {height}
supplies:
  - {{name: Diffuser, centre: [{width / 2}, {depth / 2}, {sz}], size: [0.6, 0.6, 0],
     flow_m3_h: {flow}, temperature_c: {supply_c}}}
returns:
  - {{name: Return, centre: [{width / 4}, {depth / 2}, {rz}], size: [0.6, 0.6, 0]}}
heat_sources:
  - {{name: Load, kind: equipment, centre: [{width / 2}, {depth / 2}, 0.5],
     size: [1, 1, 1], watts: {watts}}}
{openings}
"""


def write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_text(text)
    return path


def two_rooms(tmp_path: Path) -> Path:
    """Two rooms side by side, one 1 x 2 m door between them, nothing else."""
    door_a = (
        "openings:\n  - {name: Door, kind: open_side, centre: [10, 5, 1], "
        "size: [0, 1, 2], connects_to: b}"
    )
    door_b = (
        "openings:\n  - {name: Door, kind: open_side, centre: [0, 5, 1], "
        "size: [0, 1, 2], connects_to: a}"
    )
    write(tmp_path, "a.yaml", room_text("a", supply_c=14, openings=door_a))
    write(tmp_path, "b.yaml", room_text("b", supply_c=20, openings=door_b))
    return write(
        tmp_path,
        "t.yaml",
        """
id: two
name: Two rooms
spaces:
  - {id: a, room: a.yaml}
  - {id: b, room: b.yaml, origin: [10, 0, 0]}
connections:
  - {from: a.Door, to: b.Door}
""",
    )


def test_door_between_two_rooms_matches_the_exchange_formula(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    result = solve_network(terminal)
    assert result.converged
    a, b = result.space("a"), result.space("b")
    assert a.room_c < b.room_c
    link = result.links[0]
    # Balanced supplies: the door carries no net flow, so the neutral plane is
    # at mid-height and each way is (C_d / 3) W sqrt(g' H^3).
    assert link.a_to_b_m3_s == pytest.approx(link.b_to_a_m3_s, rel=1e-3)
    assert link.neutral_plane_m == pytest.approx(1.0, abs=0.05)
    expected = buoyancy_exchange_m3_s(1, 2, a.mixed_c, b.mixed_c)
    assert link.a_to_b_m3_s == pytest.approx(expected, rel=0.02)
    # Cold air flows low from a into b: b's door gain is negative.
    assert link.heat_to_a_w > 0


def test_door_exchange_warms_the_cool_room(tmp_path):
    path = two_rooms(tmp_path)
    shut = path.read_text() + "scenarios:\n  shut: {open: {a.Door: 0}}\n"
    path.write_text(shut)
    joined = solve_network(load_terminal(path, library=tmp_path))
    apart = solve_network(load_terminal(path, "shut", library=tmp_path))
    assert apart.links == []
    assert joined.space("a").room_c > apart.space("a").room_c
    assert joined.space("b").room_c < apart.space("b").room_c


def test_pressure_alone_drives_the_orifice_flow(tmp_path):
    """Pressurise one room: the extra supply leaves through its outdoor door."""
    door = (
        "openings:\n  - {name: Door, kind: open_side, centre: [5, 0, 1], "
        "size: [1, 0, 2]}"
    )
    write(tmp_path, "p.yaml", room_text("p", supply_c=30, watts=0, openings=door))
    path = write(
        tmp_path,
        "t.yaml",
        """
id: pressed
name: Pressurised
outdoor_c: 30
spaces:
  - {id: p, room: p.yaml, pressurisation_m3_h: 360}
""",
    )
    result = solve_network(load_terminal(path, library=tmp_path))
    link = result.links[0]
    assert link.a_to_b_m3_s == pytest.approx(0.1, rel=1e-3)
    assert link.b_to_a_m3_s == pytest.approx(0.0, abs=1e-4)
    # Same temperature both sides: one pressure over the door, C_d A sqrt(2 dp / rho).
    dp = result.space("p").pressure_pa
    assert pressure_flow_m3_s(2.0, dp) == pytest.approx(0.1, rel=0.01)


def test_stack_effect_in_a_tall_space(tmp_path):
    """Warm tall atrium with a low and a high vent: in low, out high."""
    vents = (
        "openings:\n"
        "  - {name: Low, kind: open_side, centre: [5, 0, 1], size: [2, 0, 1]}\n"
        "  - {name: High, kind: open_side, centre: [5, 10, 14], size: [2, 0, 1]}"
    )
    text = room_text(
        "tall",
        height=15,
        supply_c=24,
        watts=20000,
        openings=vents,
        supply_z=2,
        returns_z=1,
    )
    write(tmp_path, "tall.yaml", text)
    path = write(
        tmp_path,
        "t.yaml",
        "id: stack\nname: Stack\noutdoor_c: 20\nspaces:\n"
        "  - {id: tall, room: tall.yaml}\n",
    )
    terminal = load_terminal(path, library=tmp_path)
    network = Network(terminal)
    result = network.solve()
    assert result.converged
    space = result.space("tall")
    # No heat up there: the roof zone is the occupied air risen to the vent.
    assert space.roof_c is not None
    assert space.roof_c >= space.mixed_c > 20
    low = next(lk for lk in result.links if lk.name == "tall.Low")
    high = next(lk for lk in result.links if lk.name == "tall.High")
    assert low.b_to_a_m3_s > 0.1
    assert low.a_to_b_m3_s < 0.01
    assert high.a_to_b_m3_s > 0.1
    assert high.b_to_a_m3_s < 0.01
    assert low.b_to_a_m3_s == pytest.approx(high.a_to_b_m3_s, rel=1e-3)
    # Equal vents share the stack pressure: each takes half the difference in
    # weight of the outdoor and indoor columns between them.
    split = occupied_top_m(terminal.rooms["tall"])
    lower, upper = network.x[1], network.x[2]
    column = (density_ratio(20) - density_ratio(lower)) * (split - 1) + (
        density_ratio(20) - density_ratio(upper)
    ) * (14 - split)
    stack = AIR_DENSITY_KG_M3 * GRAVITY_M_S2 * column
    assert low.b_to_a_m3_s == pytest.approx(
        pressure_flow_m3_s(2.0, stack / 2), rel=0.03
    )


def test_total_load_is_every_gain_and_the_outdoor_air(tmp_path):
    """Across the terminal, the coils remove the gains plus the outdoor air's heat."""
    path = Path("rooms/terminals/demo-terminal.yaml")
    terminal = load_terminal(path)
    network = Network(terminal)
    result = network.solve()
    assert result.converged
    _, temps = network._state(network.x)
    gains = sum(z.gains_w for z in network.zones)
    envelope = sum(
        z.conductance_w_k * (network.outdoor_c - temps[i])
        for i, z in enumerate(network.zones)
    )
    q, _, _, zone_b, ta, tb = network.strip_flows(network.x)
    outdoors = zone_b < 0
    rho_cp = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K
    # Outdoor air in at outdoor temperature, out at the room's; the supplies
    # and returns balance in every space, so net in equals net out.
    air = rho_cp * float(
        (np.maximum(-q, 0) * tb - np.maximum(q, 0) * ta)[outdoors].sum()
    )
    supply_heat = rho_cp * sum(z.supply_heat for z in network.zones)
    returned = rho_cp * sum(
        z.return_m3_s * temps[i] for i, z in enumerate(network.zones)
    )
    assert returned - supply_heat == pytest.approx(gains + envelope + air, rel=1e-4)
    assert result.total_load_w == pytest.approx(returned - supply_heat, rel=1e-3)


def test_fifty_spaces_solve_in_under_a_second(tmp_path):
    doors = (
        "openings:\n"
        "  - {name: West, kind: open_side, centre: [0, 5, 1], size: [0, 2, 2], "
        "connects_to: x}\n"
        "  - {name: East, kind: open_side, centre: [10, 5, 1], size: [0, 2, 2], "
        "connects_to: x}"
    )
    for k in range(50):
        text = room_text(f"r{k}", supply_c=14 + k % 6, openings=doors)
        text = text.replace(
            "connects_to: x}\n  - {name: East",
            f"connects_to: {'outdoors' if k == 0 else f's{k - 1}'}}}\n  - {{name: East",
        )
        text = text.replace(
            "connects_to: x}",
            f"connects_to: {'outdoors' if k == 49 else f's{k + 1}'}}}",
        )
        write(tmp_path, f"r{k}.yaml", text)
    spaces = "\n".join(
        f"  - {{id: s{k}, room: r{k}.yaml, origin: [{10 * k}, 0, 0]}}"
        for k in range(50)
    )
    connections = "\n".join(
        f"  - {{from: s{k}.East, to: s{k + 1}.West}}" for k in range(49)
    )
    path = write(
        tmp_path,
        "t.yaml",
        f"id: row\nname: Row\nspaces:\n{spaces}\nconnections:\n{connections}\n"
        "  - {from: s0.West, to: outdoors}\n  - {from: s49.East, to: outdoors}\n",
    )
    terminal = load_terminal(path, library=tmp_path)
    started = time.perf_counter()
    result = solve_network(terminal)
    assert time.perf_counter() - started < 1.0
    assert result.converged
    assert len(result.spaces) == 50
    assert len(result.links) == 51


def test_demo_terminal_solves_and_flags_spaces():
    result = solve_network(load_terminal(Path("rooms/terminals/demo-terminal.yaml")))
    assert result.converged
    assert len(result.spaces) == 14
    hall = result.space("departure-hall")
    assert hall.roof_c is not None
    assert hall.roof_c > hall.room_c
    flags = {s.flag for s in result.spaces}
    assert flags <= {"ok", "warm", "cool", "short"}
    assert len(flags) > 1


def test_a_drill_down_replaces_the_well_mixed_split(tmp_path):
    terminal = load_terminal(two_rooms(tmp_path), library=tmp_path)
    mixed = solve_network(terminal).space("a")
    drill = DrillResult("run", occupied_share=0.5, co2_share=0.8)
    drilled = solve_network(terminal, {"a": drill}).space("a")
    assert drilled.drilled == "run"
    expected = drilled.supply_c + 0.5 * (drilled.mixed_c - drilled.supply_c)
    assert drilled.room_c == pytest.approx(expected, abs=0.01)
    assert drilled.room_c < mixed.room_c


def test_a_drilled_tall_space_takes_the_cfd_roof_rise():
    terminal = load_terminal(Path("rooms/terminals/demo-terminal.yaml"))
    network = Network(
        terminal,
        {"arrivals": DrillResult("run", 1.0, 1.0, roof_rise_k=2.0)},
    )
    result = network.solve()
    arrivals = result.space("arrivals")
    assert arrivals.roof_c - arrivals.mixed_c == pytest.approx(2.0, abs=0.02)


def test_fans_raise_the_envelope_conductance():
    from simulation.rooms import find_room
    from simulation.terminal_network import _surface_factor

    room = find_room("gate-holdroom")
    assert _surface_factor(room, fans=False) == 1.0
    assert 1.0 < _surface_factor(room, fans=True) < 1.2


def test_aircraft_bridge_and_holdroom_join_up():
    """Part 14, C96: the aircraft at gate 1 through its jet bridge."""
    path = Path("rooms/terminals/demo-terminal.yaml")
    cooled = solve_network(load_terminal(path))
    warm = solve_network(load_terminal(path, "pca-warm"))
    assert warm.space("aircraft").room_c > cooled.space("aircraft").room_c + 5
    assert warm.space("bridge").room_c > cooled.space("bridge").room_c
    names = {link.name: link for link in cooled.links}
    for name in ("gate-1.Aerobridge door", "bridge.Aircraft"):
        link = names[name]
        assert link.a_to_b_m3_s > 0
        assert link.b_to_a_m3_s > 0
