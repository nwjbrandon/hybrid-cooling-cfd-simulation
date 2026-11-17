"""Draw a room as a picture: a top view and an isometric view, for reviews and PRs."""

from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Polygon, Rectangle
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from simulation.room import Placed, Room

COLOURS = {
    "supplies": "#1f6feb",
    "returns": "#6e7781",
    "fans": "#2a9d8f",
    "obstacles": "#8c8c8c",
    "people": "#e76f51",
    "heat_sources": "#e9c46a",
}


def render_room(room: Room, path: Path) -> None:
    """Write a PNG with the room's top view and an isometric view."""
    figure = plt.figure(figsize=(13, 6), dpi=110)
    _top_view(room, figure.add_subplot(1, 2, 1))
    _isometric(room, figure.add_subplot(1, 2, 2, projection="3d"))
    figure.suptitle(f"{room.name} ({room.id})")
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)


def _top_view(room: Room, axes: plt.Axes) -> None:
    axes.add_patch(Polygon(room.footprint, closed=True, fill=False, linewidth=2))
    for level in room.levels:
        for void in level.voids:
            axes.add_patch(Polygon(void, closed=True, fill=False, linestyle="--"))
    for obstacle in room.obstacles:
        if obstacle.polygon:
            axes.add_patch(
                Polygon(obstacle.polygon, closed=True, color=COLOURS["obstacles"])
            )
    for name in ("obstacles", "people", "heat_sources", "supplies", "returns"):
        for item in getattr(room, name):
            if getattr(item, "polygon", None):
                continue
            (x0, y0, _), (x1, y1, _) = item.bounds()
            axes.add_patch(
                Rectangle(
                    (x0, y0),
                    max(x1 - x0, 0.05),
                    max(y1 - y0, 0.05),
                    color=COLOURS[name],
                    alpha=0.25 if name in ("people", "heat_sources") else 0.8,
                )
            )
    for fan in room.fans:
        axes.add_patch(
            Circle(fan.centre[:2], fan.diameter_m / 2, color=COLOURS["fans"], alpha=0.8)
        )
    for wall in room.external_walls:
        (x1, y1) = room.footprint[wall.edge]
        (x2, y2) = room.footprint[(wall.edge + 1) % len(room.footprint)]
        axes.plot([x1, x2], [y1, y2], color="#d1242f", linewidth=4, alpha=0.6)
    xs = [p[0] for p in room.footprint]
    ys = [p[1] for p in room.footprint]
    axes.set_xlim(min(xs) - 0.5, max(xs) + 0.5)
    axes.set_ylim(min(ys) - 0.5, max(ys) + 0.5)
    axes.set_aspect("equal")
    axes.set_title("Top view (red: external walls)")
    axes.set_xlabel("x (m)")
    axes.set_ylabel("y (m)")
    handles = [
        Rectangle((0, 0), 1, 1, color=colour, alpha=0.8) for colour in COLOURS.values()
    ]
    axes.legend(
        handles,
        [k.replace("_", " ") for k in COLOURS],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=len(COLOURS),
        fontsize=7,
    )


def _isometric(room: Room, axes: plt.Axes) -> None:
    footprint = room.footprint
    for z in (0.0, room.height_m):
        loop = [*footprint, footprint[0]]
        axes.plot(
            [p[0] for p in loop],
            [p[1] for p in loop],
            [z] * len(loop),
            color="black",
            linewidth=0.8,
        )
    for x, y in footprint:
        axes.plot([x, x], [y, y], [0, room.height_m], color="black", linewidth=0.5)
    for solid in room.solids():
        if solid.polygon:
            (_, _, z0), (_, _, z1) = solid.bounds()
            for outline in [solid.outline(), *solid.holes]:
                for z in (z0, z1):
                    loop = [*outline, outline[0]]
                    axes.plot(
                        [p[0] for p in loop],
                        [p[1] for p in loop],
                        [z] * len(loop),
                        color=COLOURS["obstacles"],
                        linewidth=0.8,
                    )
    for name in ("obstacles", "supplies", "returns", "people", "heat_sources"):
        for item in getattr(room, name):
            if getattr(item, "polygon", None):
                continue
            _box(axes, item, COLOURS[name], 0.15 if name == "people" else 0.6)
    for fan in room.fans:
        axes.scatter(*fan.centre, color=COLOURS["fans"], s=60)
    axes.set_box_aspect(
        (
            max(p[0] for p in footprint) - min(p[0] for p in footprint),
            max(p[1] for p in footprint) - min(p[1] for p in footprint),
            room.height_m,
        )
    )
    axes.set_title("Isometric")


def _box(axes: plt.Axes, item: Placed, colour: str, alpha: float) -> None:
    (x0, y0, z0), (x1, y1, z1) = item.bounds()
    corners = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (0, 1, 2, 3),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (2, 3, 7, 6),
        (1, 2, 6, 5),
        (0, 3, 7, 4),
    ]
    axes.add_collection3d(
        Poly3DCollection(
            [[corners[i] for i in face] for face in faces],
            facecolor=colour,
            alpha=alpha,
            edgecolor="none",
        )
    )
