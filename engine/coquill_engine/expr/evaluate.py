"""Evaluate expressions against the render context. Owner: WP-A2.

There is no second interpreter: :func:`truth` compiles the canonical source
with ``environment.make_environment().compile_expression`` and calls it with
the context built by ``render.context.build_context`` (DESIGN.md §5.3).
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Mapping

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate, ExprRef


class Truth(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"  # some name it reads is unanswered or pending


def truth(expr: ExprRef, context: Mapping[str, Any], *, answered: set[str]) -> Truth:
    """Tri-state truth. UNKNOWN when any of ``expr.names`` (resolved for loop
    items) is not in ``answered``; otherwise evaluate with Jinja and apply
    Python truthiness to the result. Never raises for StrictUndefined: an
    undefined name here is a bug (InternalError)."""
    raise not_implemented("truth")


def value(expr: ExprRef, context: Mapping[str, Any]) -> Any:
    """Evaluate a computed value or rule check (all inputs answered)."""
    raise not_implemented("value")


def reachable(
    compiled: CompiledTemplate, context: Mapping[str, Any], answered: set[str]
) -> dict[str, Truth]:
    """``when`` of every field (top level) -> Truth. Item fields are resolved
    per item by ``job.state`` with an item-scoped context."""
    raise not_implemented("reachable")
