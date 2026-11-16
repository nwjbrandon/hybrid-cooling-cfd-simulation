import pytest

from simulation.room_text import RoomTextError, parse_text, position, to_plain


def test_parses_yaml_and_json_to_plain_values():
    yaml_tree = parse_text("a: 1\nb: [1.5, 2]\nc: true\nd: null\ne: text\n")
    json_tree = parse_text('{"a": 1, "b": [1.5, 2], "c": true, "d": null, "e": "text"}')
    expected = {"a": 1, "b": [1.5, 2], "c": True, "d": None, "e": "text"}
    assert to_plain(yaml_tree) == expected
    assert to_plain(json_tree) == expected
    assert type(to_plain(yaml_tree)["c"]) is bool


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a: &x 1\nb: *x\n", "anchors"),
        ("a: !!python/object:os.system {}\n", "tag"),
        ("a: !custom 1\n", "tag"),
        ("a: [1, 2\n", "not valid YAML"),
    ],
)
def test_refuses_unsafe_or_broken_text(text, message):
    with pytest.raises(RoomTextError, match=message):
        parse_text(text)


def test_refuses_a_lone_alias_with_its_line():
    with pytest.raises(RoomTextError, match=r"aliases.*line 2"):
        parse_text("a: 1\nb: *x\n")


def test_refuses_oversized_text():
    with pytest.raises(RoomTextError, match="over 1 MB"):
        parse_text("a: " + "x" * 1_000_001)


def test_position_finds_nested_nodes():
    tree = parse_text("id: x\nsupplies:\n  - name: A\n    flow_m3_h: -1\n")
    assert position(tree, ["supplies", 0, "flow_m3_h"]) == (4, 5)
    assert position(tree, ["supplies", 0, "missing"]) == (3, 5)
    assert position(tree, ["nothing"]) == (1, 1)
