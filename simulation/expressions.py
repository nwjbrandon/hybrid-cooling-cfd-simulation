"""Evaluate arithmetic in room files: `"${width / 2}"`, with no `eval`.

Room files are shared and uploaded, so expressions are parsed by a small
recursive-descent grammar that only knows numbers, variable names, `+ - * /`,
parentheses, unary minus and the functions `min`, `max` and `round`:

    expr   := term (("+" | "-") term)*
    term   := unary (("*" | "/") unary)*
    unary  := "-" unary | atom
    atom   := NUMBER | NAME | NAME "(" expr ("," expr)* ")" | "(" expr ")"

A string that is exactly `${...}` becomes a number; `${...}` inside longer
text (a name like `"Desk ${n}"`) is replaced by the number's text.
"""

import math
import re
from collections.abc import Callable, Mapping

TOKEN = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+)|([A-Za-z_]\w*)|(.))")
PLACEHOLDER = re.compile(r"\$\{([^{}]*)\}")
FUNCTIONS: dict[str, Callable[..., float]] = {
    "min": min,
    "max": max,
    "round": lambda value, digits=0: round(value, int(digits)),
}
MAX_LENGTH = 200


class ExpressionError(ValueError):
    """An expression that isn't plain arithmetic over known variables."""


def evaluate(text: str, variables: Mapping[str, float]) -> float:
    """Return the value of an arithmetic expression.

    Raises:
        ExpressionError: The text isn't arithmetic, or names an unknown variable.
    """
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"expression is over {MAX_LENGTH} characters")
    parser = _Parser(_tokens(text), variables, text)
    value = parser.expression()
    if parser.peek() is not None:
        raise ExpressionError(f"unexpected {parser.peek()!r} in {text!r}")
    if not math.isfinite(value):
        raise ExpressionError(f"{text!r} isn't a finite number")
    return int(value) if float(value).is_integer() else value


def substitute(value: object, variables: Mapping[str, float]) -> object:
    """Replace `${...}` in a string; other values are returned unchanged."""
    if not isinstance(value, str) or "${" not in value:
        return value
    whole = PLACEHOLDER.fullmatch(value.strip())
    if whole:
        return evaluate(whole.group(1), variables)
    return PLACEHOLDER.sub(
        lambda match: _format(evaluate(match.group(1), variables)), value
    )


def _format(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else f"{number:g}"


def _tokens(text: str) -> list[tuple[str, str]]:
    tokens = []
    position = 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match or match.end() == position:
            break
        number, name, symbol = match.groups()
        if number is not None:
            tokens.append(("number", number))
        elif name is not None:
            tokens.append(("name", name))
        elif symbol is not None:
            if symbol not in "+-*/(),":
                raise ExpressionError(f"{symbol!r} isn't allowed in {text!r}")
            tokens.append(("symbol", symbol))
        position = match.end()
    return tokens


class _Parser:
    def __init__(
        self, tokens: list[tuple[str, str]], variables: Mapping[str, float], text: str
    ):
        self.tokens = tokens
        self.index = 0
        self.variables = variables
        self.text = text
        self.depth = 0

    def peek(self) -> str | None:
        return self.tokens[self.index][1] if self.index < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        if self.index >= len(self.tokens):
            raise ExpressionError(f"{self.text!r} ends too soon")
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, symbol: str) -> None:
        kind, value = self.take()
        if (kind, value) != ("symbol", symbol):
            raise ExpressionError(f"expected {symbol!r} in {self.text!r}")

    def expression(self) -> float:
        self.depth += 1
        if self.depth > 50:
            raise ExpressionError(f"{self.text!r} is nested too deeply")
        value = self.term()
        while self.peek() in ("+", "-"):
            operator = self.take()[1]
            right = self.term()
            value = value + right if operator == "+" else value - right
        self.depth -= 1
        return value

    def term(self) -> float:
        value = self.unary()
        while self.peek() in ("*", "/"):
            operator = self.take()[1]
            right = self.unary()
            if operator == "*":
                value *= right
            elif right == 0:
                raise ExpressionError(f"division by zero in {self.text!r}")
            else:
                value /= right
        return value

    def unary(self) -> float:
        if self.peek() == "-":
            self.take()
            return -self.unary()
        if self.peek() == "+":
            self.take()
            return self.unary()
        return self.atom()

    def atom(self) -> float:
        kind, value = self.take()
        if kind == "number":
            return float(value)
        if kind == "symbol" and value == "(":
            inner = self.expression()
            self.expect(")")
            return inner
        if kind == "name":
            if self.peek() == "(":
                if value not in FUNCTIONS:
                    raise ExpressionError(f"unknown function {value!r}")
                self.take()
                arguments = [self.expression()]
                while self.peek() == ",":
                    self.take()
                    arguments.append(self.expression())
                self.expect(")")
                try:
                    return float(FUNCTIONS[value](*arguments))
                except TypeError as error:
                    raise ExpressionError(f"bad arguments to {value}()") from error
            if value not in self.variables:
                raise ExpressionError(f"unknown variable {value!r}")
            return float(self.variables[value])
        raise ExpressionError(f"unexpected {value!r} in {self.text!r}")
