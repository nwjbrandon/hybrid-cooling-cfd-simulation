"""Write rooms/plans/sample-office.dxf: a small plan for the DXF import.

An invented 20 x 12 m office in millimetres, as a CAD plan would be: the outline
with a notch, round columns, a reception counter, a door, eight Titus TMS
diffuser blocks with name and flow attributes, and two return grilles as points.

    uv run python scripts/make_sample_plan.py
"""

from pathlib import Path

import ezdxf

OUT = Path(__file__).resolve().parent.parent / "rooms" / "plans" / "sample-office.dxf"


def sample_plan() -> ezdxf.document.Drawing:
    """Return the sample plan as a drawing."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # millimetres
    for layer in ("ROOM", "COLUMNS", "OBSTACLES", "DOORS", "SUPPLIES", "RETURNS"):
        doc.layers.add(layer)
    block = doc.blocks.new("titus-tms-600")
    block.add_lwpolyline(
        [(-300, -300), (300, -300), (300, 300), (-300, 300)], close=True
    )
    block.add_attdef("NAME", (0, 0))
    block.add_attdef("FLOW", (0, -200))
    msp = doc.modelspace()
    origin = (100_000, 50_000)  # plans rarely start at 0, 0

    def at(x: float, y: float) -> tuple[float, float]:
        return (origin[0] + x * 1000, origin[1] + y * 1000)

    outline = [(0, 0), (20, 0), (20, 12), (6, 12), (6, 9), (0, 9)]
    msp.add_lwpolyline(
        [at(*p) for p in outline], close=True, dxfattribs={"layer": "ROOM"}
    )
    for x in (7, 13):
        msp.add_circle(at(x, 6), 250, dxfattribs={"layer": "COLUMNS"})
    counter = [(1, 1), (4, 1), (4, 1.8), (1, 1.8)]
    msp.add_lwpolyline(
        [at(*p) for p in counter], close=True, dxfattribs={"layer": "OBSTACLES"}
    )
    msp.add_line(at(15, 0), at(16.8, 0), dxfattribs={"layer": "DOORS"})
    k = 0
    for y in (3, 7.5):
        for x in (3.5, 8.5, 13.5, 17.5):
            k += 1
            insert = msp.add_blockref(
                "titus-tms-600", at(x, y), dxfattribs={"layer": "SUPPLIES"}
            )
            insert.add_auto_attribs({"NAME": f"Diffuser {k}", "FLOW": "320"})
    for x, y in ((10, 11.4), (19.4, 1)):
        msp.add_point(at(x, y), dxfattribs={"layer": "RETURNS"})
    return doc


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    sample_plan().saveas(OUT)
    print(f"Wrote {OUT}")
