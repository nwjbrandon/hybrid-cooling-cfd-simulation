from simulation.room import Room
from simulation.room_checks import CELL_BUDGET, check_room


def _room(box_room: Room, **changes) -> Room:
    return Room.model_validate(box_room.model_dump() | changes)


def test_box_room_has_no_warnings(box_room):
    assert check_room(box_room) == []


def test_supply_past_the_wall(box_room):
    supply = box_room.supplies[0].model_copy(update={"centre": (0.1, 1.5, 2.5)})
    (warning,) = check_room(_room(box_room, supplies=[supply.model_dump()]))
    assert "reaches past the walls" in warning.message
    assert (warning.list_name, warning.index) == ("supplies", 0)


def test_grille_off_every_surface(box_room):
    grille = box_room.returns[0].model_copy(update={"centre": (3.5, 1.5, 1.5)})
    (warning,) = check_room(_room(box_room, returns=[grille.model_dump()]))
    assert "isn't on the floor, ceiling or a wall" in warning.message


def test_wall_grille_is_on_a_surface(box_room):
    grille = box_room.returns[0].model_copy(
        update={"centre": (4.0, 1.5, 1.5), "size": (0, 0.5, 0.3)}
    )
    assert check_room(_room(box_room, returns=[grille.model_dump()])) == []


def test_diffusers_too_close(box_room):
    first = box_room.supplies[0].model_dump()
    second = first | {"name": "Supply 2", "centre": (1.8, 1.5, 2.5)}
    (warning,) = check_room(_room(box_room, supplies=[first, second]))
    assert "0.30 m apart" in warning.message


def test_people_inside_an_obstacle(box_room):
    people = box_room.people[0].model_copy(update={"size": (0.5, 0.5, 0.5)})
    people = people.model_copy(update={"centre": (2, 1.5, 0.4)})
    (warning,) = check_room(_room(box_room, people=[people.model_dump()]))
    assert "heat has no air" in warning.message


def test_mesh_over_budget(box_room):
    big = [[0, 0], [120, 0], [120, 80], [0, 80]]
    room = _room(box_room, footprint=big)
    messages = [w.message for w in check_room(room)]
    assert any("fine mesh" in m and f"{CELL_BUDGET:,}" in m for m in messages)
