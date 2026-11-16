import pytest

from simulation.expressions import ExpressionError, evaluate, substitute

VARS = {"width": 18, "depth": 10.5, "n": 3}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1 + 2 * 3", 7),
        ("(1 + 2) * 3", 9),
        ("width / 2", 9),
        ("-depth + 0.5", -10),
        ("min(width, depth) - max(1, 2)", 8.5),
        ("round(depth / 4, 1)", 2.6),
        ("1e3 / 4", 250),
        (".5 * 4", 2),
    ],
)
def test_evaluates_arithmetic(text, value):
    assert evaluate(text, VARS) == pytest.approx(value)


@pytest.mark.parametrize(
    "text",
    [
        "__import__('os')",
        "width.__class__",
        "open('x')",
        "width ** 2",
        "unknown + 1",
        "1 / 0",
        "lambda: 1",
        "1 +",
        "(1",
        "x" * 300,
        "[1, 2]",
    ],
)
def test_refuses_anything_but_arithmetic(text):
    with pytest.raises(ExpressionError):
        evaluate(text, VARS)


def test_substitute_whole_and_inline():
    assert substitute("${width}", VARS) == 18
    assert substitute(" ${n * 2} ", VARS) == 6
    assert substitute("Desk ${n}", VARS) == "Desk 3"
    assert substitute("Area ${depth * 2}", VARS) == "Area 21"
    assert substitute("plain", VARS) == "plain"
    assert substitute(4, VARS) == 4
