import numpy as np
import pytest

from simulation.case.warm_start import (
    WARM_START_ITERATION,
    WarmStartError,
    mesh_signature,
    seed_fields,
)

OURS = """FoamFile {{ object {name}; }}
dimensions [0 0 0 1 0 0 0];

internalField   uniform 297.5;

boundaryField
{{
    supply_0 {{ type fixedValue; value uniform 288.15; }}
}}
"""
THEIRS = """FoamFile {{ object {name}; }}
dimensions [0 0 0 1 0 0 0];

internalField   nonuniform List<scalar>
3
(
301
302
303
)
;

boundaryField
{{
    supply_0 {{ type fixedValue; value uniform 290; }}
}}
"""


def _case(root, time, names, template):
    folder = root / time
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_text(template.format(name=name))


def test_seed_copies_internal_fields_and_keeps_our_boundaries(tmp_path):
    ours, theirs = tmp_path / "new", tmp_path / "old"
    _case(ours, "0", ["T", "U", "k"], OURS)
    _case(theirs, "0", ["T"], OURS)
    _case(theirs, "4033", ["T", "U"], THEIRS)
    copied = seed_fields(ours, theirs)
    assert copied == ["U", "T"]  # k isn't in the source: it starts as before
    start = ours / str(WARM_START_ITERATION)
    assert not (ours / "0").exists()
    text = (start / "T").read_text()
    assert "nonuniform List<scalar>\n3\n(\n301" in text
    assert "value uniform 288.15" in text  # the new scenario's supply
    assert "uniform 297.5" in (start / "k").read_text()


def test_seed_needs_a_result(tmp_path):
    ours, theirs = tmp_path / "new", tmp_path / "old"
    _case(ours, "0", ["T", "U"], OURS)
    _case(theirs, "0", ["T", "U"], OURS)
    with pytest.raises(WarmStartError, match="no result"):
        seed_fields(ours, theirs)


def test_signature_changes_with_the_mesh():
    lines = [[0, 1, 2], [0, 1], [0, 0.5, 1]]
    fluid = np.arange(4)
    base = mesh_signature(lines, fluid, {"supply_0": 4})
    assert base == mesh_signature(lines, fluid.copy(), {"supply_0": 4})
    assert base != mesh_signature(lines, np.arange(3), {"supply_0": 4})
    assert base != mesh_signature(lines, fluid, {"supply_0": 5})
    assert base != mesh_signature(
        [[0, 1, 2.1], [0, 1], [0, 0.5, 1]], fluid, {"supply_0": 4}
    )
