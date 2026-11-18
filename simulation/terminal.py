"""A terminal file: spaces from room files, joined at their openings (part 08).

Openings are defined once, in the room files; the terminal file places each
room (`origin`, in metres) and pairs openings, `space.Opening name` to
`space.Opening name` or `outdoors`. Two paired openings must have the same size
within 5 cm and sit at the same place within 0.5 m. Spaces may stand on one
another (`origin` z), with a floor between them, but may not overlap. A
terminal scenario changes the outdoor temperature, how far each connection is
open, the people and the systems' supply temperatures.
`simulation.terminal_network` solves it (level A) and `simulation.terminal_drill`
runs CFD of one space inside it (level B).
"""

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML

from simulation.room import Opening, Room, Scenario, Vec3
from simulation.room_source import ROOMS_DIR, RoomFileError, resolve_file
from simulation.terminal_levels import Stack, overlap_problems

TERMINALS_DIR = ROOMS_DIR / "terminals"
SIZE_TOLERANCE_M = 0.05
PLACE_TOLERANCE_M = 0.5
OUTDOORS = "outdoors"
ID_PATTERN = r"^[a-z0-9][a-z0-9-]*$"


class ConnectionState(BaseModel):
    """How a connection is set in a scenario."""

    model_config = ConfigDict(extra="forbid")

    open_fraction: float = Field(
        default=1.0, ge=0, le=1, description="Share of the opening's width open"
    )


class Connection(BaseModel):
    """Two paired openings, or an opening and outdoors."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str = Field(alias="from", description="space.Opening name")
    to: str = Field(description="space.Opening name, or outdoors")
    state: ConnectionState = ConnectionState()


class TerminalSpace(BaseModel):
    """A room placed in the terminal."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    room: str = Field(description="Room file, from the terminal file's folder")
    origin: Vec3 = (0.0, 0.0, 0.0)
    scenario: str | None = Field(default=None, description="A named room scenario")
    pressurisation_m3_h: float = Field(
        default=0.0,
        description="Supply less return: positive pushes air out of the openings",
    )
    mixing: float | None = Field(
        default=None,
        ge=0,
        description="Tall spaces: air mixed between the occupied and roof zones, "
        "as a share of the supply (the network's default when not given)",
    )


class TerminalSystem(BaseModel):
    """An air-handling unit and the spaces it serves."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    supply_c: float = Field(ge=5, le=30)
    serves: list[str] = Field(min_length=1)


class TerminalScenario(BaseModel):
    """A what-if over the whole terminal."""

    model_config = ConfigDict(extra="forbid")

    outdoor_c: float | None = Field(default=None, ge=-10, le=50)
    people_scale: float | None = Field(
        default=None, ge=0, le=3, description="Every space's people times this"
    )
    open: dict[str, float] = Field(
        default_factory=dict,
        description="Open fraction by connection (its `from`)",
    )
    supply_c: dict[str, float] = Field(
        default_factory=dict, description="Supply temperature by system id"
    )


class Terminal(BaseModel):
    """A terminal: spaces, how their openings connect, and the systems."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    name: str
    description: str = ""
    outdoor_c: float = Field(default=33.0, ge=-10, le=50)
    spaces: list[TerminalSpace] = Field(min_length=1)
    connections: list[Connection] = []
    systems: list[TerminalSystem] = []
    scenarios: dict[str, TerminalScenario] = {}


class TerminalError(ValueError):
    """The terminal file is invalid: every problem, one per line."""

    def __init__(self, problems: list[str]):
        """Keep the problems and join them into the message."""
        self.problems = problems
        super().__init__("\n".join(problems))


@dataclass(frozen=True)
class OpeningRef:
    """One side of a connection: a space's opening."""

    space: str
    opening: Opening


@dataclass(frozen=True)
class Link:
    """A resolved connection: side `a`, and side `b` or outdoors (None)."""

    name: str
    a: OpeningRef
    b: OpeningRef | None
    open_fraction: float


@dataclass
class ResolvedTerminal:
    """A terminal with its rooms resolved and a scenario applied."""

    terminal: Terminal
    rooms: dict[str, Room]
    scenarios: dict[str, Scenario]
    links: list[Link]
    outdoor_c: float
    scenario_name: str | None = None
    path: Path | None = None
    mixing: dict[str, float | None] = field(default_factory=dict)

    def space(self, space_id: str) -> TerminalSpace:
        """Return a space by id.

        Raises:
            KeyError: No such space.
        """
        for space in self.terminal.spaces:
            if space.id == space_id:
                return space
        raise KeyError(space_id)


def read_terminal(path: Path) -> Terminal:
    """Read and validate a terminal file's fields.

    Raises:
        TerminalError: Not YAML, or a field is wrong.
    """
    try:
        data = YAML(typ="safe").load(path.read_text())
        return Terminal.model_validate(data)
    except ValidationError as error:
        raise TerminalError(
            [
                f"{path.name}: {'.'.join(str(p) for p in e['loc'])}: {e['msg']}"
                for e in error.errors()
            ]
        ) from error
    except Exception as error:  # ruamel's parse errors share no base class
        if isinstance(error, TerminalError):
            raise
        raise TerminalError([f"{path.name}: {error}"]) from error


def load_terminal(
    path: Path,
    scenario: str | None = None,
    library: Path = ROOMS_DIR,
    adjust: TerminalScenario | None = None,
) -> ResolvedTerminal:
    """Read a terminal file, resolve its rooms, pair its openings, apply a scenario.

    `adjust` changes the named scenario further (the page's what-if controls).

    Raises:
        TerminalError: Every problem found, so they can all be fixed at once.
    """
    terminal = read_terminal(path)
    problems: list[str] = []
    what = terminal.scenarios.get(scenario) if scenario else TerminalScenario()
    if what is None:
        raise TerminalError([f"no terminal scenario named {scenario}"])
    if adjust is not None:
        what = what.model_copy(
            update={
                **{
                    k: v
                    for k, v in adjust
                    if k not in ("open", "supply_c") and v is not None
                },
                "open": {**what.open, **adjust.open},
                "supply_c": {**what.supply_c, **adjust.supply_c},
            }
        )
    rooms: dict[str, Room] = {}
    scenarios: dict[str, Scenario] = {}
    outdoor_c = what.outdoor_c if what.outdoor_c is not None else terminal.outdoor_c
    supply = _system_supply(terminal, what, problems)
    seen = set()
    for space in terminal.spaces:
        if space.id in seen:
            problems.append(f"space {space.id} appears twice")
        seen.add(space.id)
        try:
            room, base = _space_room(path.parent, space, library)
        except (RoomFileError, KeyError, OSError) as error:
            problems.append(f"space {space.id}: {_reason(error)}")
            continue
        update: dict = {"outdoor_c": outdoor_c}
        if space.id in supply:
            update["supply_c"] = supply[space.id]
        if what.people_scale is not None:
            update["people"] = base.people * what.people_scale
        rooms[space.id] = room
        scenarios[space.id] = base.model_copy(update=update)
    links = _pair(terminal, rooms, what, problems) if rooms else []
    problems.extend(overlap_problems(stacks(terminal, rooms)))
    if problems:
        raise TerminalError(problems)
    return ResolvedTerminal(
        terminal=terminal,
        rooms=rooms,
        scenarios=scenarios,
        links=links,
        outdoor_c=outdoor_c,
        scenario_name=scenario,
        path=path,
        mixing={s.id: s.mixing for s in terminal.spaces},
    )


def _reason(error: Exception) -> str:
    if isinstance(error, KeyError):
        return f"no room scenario named {error.args[0]}"
    return str(error).replace("\n", "; ")


def _space_room(
    folder: Path, space: TerminalSpace, library: Path
) -> tuple[Room, Scenario]:
    path = (folder / space.room).resolve()
    if not path.is_file():
        path = (library / space.room).resolve()
    if not path.is_relative_to(library.resolve()):
        raise OSError(f"{space.room} is outside the room library")
    resolved = resolve_file(path, library=library)
    if space.scenario is None:
        return resolved.room, resolved.scenario
    named = resolved.find_scenario(space.scenario)
    return named.room or resolved.room, named.scenario


def _system_supply(
    terminal: Terminal, what: TerminalScenario, problems: list[str]
) -> dict[str, float]:
    ids = {s.id for s in terminal.spaces}
    supply: dict[str, float] = {}
    for system in terminal.systems:
        value = what.supply_c.get(system.id, system.supply_c)
        for space in system.serves:
            if space not in ids:
                problems.append(f"system {system.id} serves {space}: no such space")
            elif space in supply:
                problems.append(f"space {space} is served by two systems")
            supply[space] = value
    unknown = set(what.supply_c) - {s.id for s in terminal.systems}
    problems.extend(f"scenario sets supply_c of {u}: no such system" for u in unknown)
    return supply


def _side(
    text: str, rooms: dict[str, Room], problems: list[str], where: str
) -> OpeningRef | None:
    space, dot, name = text.partition(".")
    if not dot:
        problems.append(f"{where}: {text} isn't space.Opening name")
        return None
    room = rooms.get(space)
    if room is None:
        problems.append(f"{where}: no space {space}")
        return None
    for opening in room.openings:
        if opening.name == name:
            return OpeningRef(space, opening)
    problems.append(f"{where}: {room.name} has no opening named {name}")
    return None


def _pair(
    terminal: Terminal,
    rooms: dict[str, Room],
    what: TerminalScenario,
    problems: list[str],
) -> list[Link]:
    origins = {s.id: s.origin for s in terminal.spaces}
    links, used = [], set()
    for connection in terminal.connections:
        label = connection.from_
        a = _side(connection.from_, rooms, problems, label)
        b = (
            None
            if connection.to == OUTDOORS
            else _side(connection.to, rooms, problems, label)
        )
        if a is None or (b is None and connection.to != OUTDOORS):
            continue
        for side in (a, b):
            if side is None:
                continue
            key = (side.space, side.opening.name)
            if key in used:
                problems.append(f"{side.space}.{side.opening.name} is paired twice")
            used.add(key)
        if b is not None:
            _check_pair(label, a, b, origins, problems)
        fraction = what.open.get(label, connection.state.open_fraction)
        if not 0 <= fraction <= 1:
            problems.append(f"{label}: open fraction {fraction} isn't 0 to 1")
        links.append(Link(label, a, b, fraction))
    unknown = set(what.open) - {c.from_ for c in terminal.connections}
    problems.extend(f"scenario opens {u}: no such connection" for u in unknown)
    for space, room in rooms.items():
        for opening in room.openings:
            if (space, opening.name) in used:
                continue
            if opening.connects_to != OUTDOORS:
                problems.append(
                    f"{space}.{opening.name} connects to {opening.connects_to} "
                    "but isn't paired"
                )
            elif opening.state == "open":
                # Not in the terminal file: to outdoors, as the room file says.
                links.append(
                    Link(f"{space}.{opening.name}", OpeningRef(space, opening), None, 1)
                )
    return links


def _check_pair(
    label: str,
    a: OpeningRef,
    b: OpeningRef,
    origins: dict[str, Vec3],
    problems: list[str],
) -> None:
    for name, x, y in (
        ("width", a.opening.width_m(), b.opening.width_m()),
        ("height", a.opening.height_m(), b.opening.height_m()),
    ):
        if abs(x - y) > SIZE_TOLERANCE_M:
            problems.append(
                f"{label}: {name} {x:g} m against {y:g} m at "
                f"{b.space}.{b.opening.name} (must match within 5 cm)"
            )
    pa, pb = (
        world(a.opening.centre, origins[a.space]),
        world(b.opening.centre, origins[b.space]),
    )
    gap = sum((u - v) ** 2 for u, v in zip(pa, pb, strict=True)) ** 0.5
    if gap > PLACE_TOLERANCE_M:
        problems.append(
            f"{label}: {gap:.1f} m from {b.space}.{b.opening.name} in the terminal "
            "(paired openings must meet)"
        )
    for side, other in ((a, b), (b, a)):
        if side.opening.connects_to not in (OUTDOORS, other.space):
            problems.append(
                f"{side.space}.{side.opening.name} says it connects to "
                f"{side.opening.connects_to}, but is paired with {other.space}"
            )


def stacks(terminal: Terminal, rooms: dict[str, Room]) -> list[Stack]:
    """Return each resolved space's outline and heights in terminal coordinates."""
    found = []
    for space in terminal.spaces:
        room = rooms.get(space.id)
        if room is None:
            continue
        ox, oy, oz = space.origin
        found.append(
            Stack(
                space.id,
                [(round(x + ox, 6), round(y + oy, 6)) for x, y in room.footprint],
                oz,
                oz + room.height_m,
            )
        )
    return found


def world(point: Vec3, origin: Vec3) -> Vec3:
    """Return a room point in terminal coordinates."""
    return (point[0] + origin[0], point[1] + origin[1], point[2] + origin[2])


def terminal_files(folder: Path = TERMINALS_DIR) -> list[Path]:
    """Return the terminal files in the library."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.yaml") if p.is_file())


def find_terminal_file(terminal_id: str, folder: Path = TERMINALS_DIR) -> Path:
    """Return the terminal file with this id.

    Raises:
        KeyError: No terminal has this id.
    """
    for path in terminal_files(folder):
        try:
            if read_terminal(path).id == terminal_id:
                return path
        except TerminalError:
            continue
    raise KeyError(terminal_id)
