"""Restricted expression AST, built from Jinja nodes. Stdlib only.

Supported: Name, Attr (loop var . attr), Const (str, int, float, bool, None),
ListConst, Compare (== != < <= > >=), In (x in [...]), Not, And, Or,
Filter (fixed set only, in tests and computed values), Loop (loop.index/first/last),
and, in overlay computed values only, Arith (+ - * /).
Anything else raises ``UnsupportedExpression`` carrying the TPL015 data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import ExprRef


class UnsupportedExpression(Exception):
    """``construct`` names what was found (e.g. "a function call")."""

    def __init__(self, construct: str, src: str) -> None:
        super().__init__(f"{construct}: {src}")
        self.construct = construct
        self.src = src


@dataclass(frozen=True)
class Expr:
    """One node. ``op``: name | attr | const | list | cmp | in | not | and | or |
    filter | loop | arith. ``args`` are child nodes; ``value`` holds the name,
    attribute, constant, operator or filter name; ``fargs`` filter arguments."""

    op: str
    value: Any = None
    args: tuple["Expr", ...] = ()
    fargs: tuple[Any, ...] = ()


def from_jinja(
    node: Any, *, loop_vars: frozenset[str] = frozenset(), allow_arith: bool = False
) -> Expr:
    """Convert a ``jinja2.nodes.Expr`` (vendored Jinja2) to :class:`Expr`."""
    raise not_implemented("expr.model.from_jinja")


def parse(
    src: str, *, loop_vars: frozenset[str] = frozenset(), allow_arith: bool = False
) -> Expr:
    """Parse an expression string (overlay rules, computed values, naming) with
    the shared environment's parser, then :func:`from_jinja`."""
    raise not_implemented("expr.model.parse")


def to_source(e: Expr) -> str:
    """Canonical Jinja source: single-quoted strings, single spaces around
    operators, explicit parentheses for every and/or under not or another
    operator. ``parse(to_source(e)) == e`` for every supported e."""
    raise not_implemented("expr.model.to_source")


def names(e: Expr) -> list[str]:
    """Dotted value paths read, in first-occurrence order, without loop.*."""
    raise not_implemented("expr.model.names")


def ref(e: Expr) -> ExprRef:
    """``ExprRef(to_source(e), names(e))``."""
    return ExprRef(src=to_source(e), names=names(e))


def conj(parts: list[Expr]) -> Expr | None:
    """AND of parts (None when empty); flattens nested ands."""
    raise not_implemented("expr.model.conj")


def disj(parts: list[Expr]) -> Expr | None:
    """OR of parts (None when empty, or when any part is None = always)."""
    raise not_implemented("expr.model.disj")


def negate(e: Expr) -> Expr:
    raise not_implemented("expr.model.negate")


def describe(e: Expr, labels: dict[str, str]) -> str:
    """Plain words for ``explain``: ``Seat is "icc" and Emergency arbitrator is yes``."""
    raise not_implemented("expr.model.describe")


@dataclass
class ChoiceTests:
    """Literals a field is compared with, gathered by the compiler."""

    field: str
    values: set[str] = field(default_factory=set)
