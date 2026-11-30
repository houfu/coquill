"""Evaluate expressions against the render context. Owner: WP-A2.

There is no second interpreter: :func:`truth` compiles the canonical source
with ``environment.make_environment().compile_expression`` and calls it with
the context built by ``render.context.build_context`` (DESIGN.md §5.3).
``compile_expression`` is always called with ``undefined_to_none=False``, so a
missing name raises instead of silently closing a branch.

Three-valued logic is applied over ``and``/``or``/``not`` (Kleene); every
*leaf* (a comparison, ``in``, a filtered or bare name) whose names are all
answered is evaluated by Jinja; a leaf reading an unanswered name is UNKNOWN.
So ``a and b`` with ``a`` answered false and ``b`` unanswered is FALSE.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Callable, Mapping

from coquill_engine.errors import InternalError
from coquill_engine.schema.compiled import CompiledTemplate, ExprRef


class Truth(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"  # some name it reads is unanswered or pending


_ENV: Any = None
_COMPILED: dict[str, Callable[..., Any]] = {}
_PARSED: dict[tuple[str, frozenset[str], bool], Any] = {}


def _env() -> Any:
    global _ENV
    if _ENV is None:
        from coquill_engine.expr.environment import make_environment

        _ENV = make_environment(purpose="evaluate")
    return _ENV


def _compiled(src: str) -> Callable[..., Any]:
    fn = _COMPILED.get(src)
    if fn is None:
        fn = _env().compile_expression(src, undefined_to_none=False)
        _COMPILED[src] = fn
    return fn


def _loop_vars(expr: ExprRef) -> frozenset[str]:
    return frozenset(n.split(".", 1)[0] for n in expr.names if "." in n)


def _parsed(src: str, loop_vars: frozenset[str], allow_arith: bool) -> Any:
    key = (src, loop_vars, allow_arith)
    tree = _PARSED.get(key)
    if tree is None:
        from coquill_engine.expr import model

        try:
            tree = model.parse(src, loop_vars=loop_vars, allow_arith=allow_arith)
        except model.UnsupportedExpression as exc:
            raise InternalError(
                f"stored expression cannot be evaluated: {exc}",
                details={"src": src},
            ) from None
        _PARSED[key] = tree
    return tree


def _call(src: str, context: Mapping[str, Any]) -> Any:
    from jinja2.exceptions import SecurityError, UndefinedError

    try:
        return _compiled(src)(**dict(context))
    except UndefinedError as exc:
        raise InternalError(
            f"expression read a name missing from the context: {exc}",
            details={"src": src},
        ) from None
    except SecurityError as exc:  # pragma: no cover - refused at compile time
        from coquill_engine.errors import SandboxViolation

        raise SandboxViolation(str(exc), details={"src": src}) from None


def _leaf_truth(src: str, context: Mapping[str, Any]) -> Truth:
    from jinja2.exceptions import UndefinedError

    result = _call(src, context)
    try:
        return Truth.TRUE if result else Truth.FALSE
    except UndefinedError as exc:
        raise InternalError(
            f"expression read a name missing from the context: {exc}",
            details={"src": src},
        ) from None


def _tri(
    node: Any,
    context: Mapping[str, Any],
    is_answered: Callable[[str], bool],
) -> Truth:
    from coquill_engine.expr import model

    if node.op == "and":
        seen_unknown = False
        for a in node.args:
            t = _tri(a, context, is_answered)
            if t is Truth.FALSE:
                return Truth.FALSE
            seen_unknown |= t is Truth.UNKNOWN
        return Truth.UNKNOWN if seen_unknown else Truth.TRUE
    if node.op == "or":
        seen_unknown = False
        for a in node.args:
            t = _tri(a, context, is_answered)
            if t is Truth.TRUE:
                return Truth.TRUE
            seen_unknown |= t is Truth.UNKNOWN
        return Truth.UNKNOWN if seen_unknown else Truth.FALSE
    if node.op == "not":
        t = _tri(node.args[0], context, is_answered)
        if t is Truth.UNKNOWN:
            return t
        return Truth.FALSE if t is Truth.TRUE else Truth.TRUE
    if not all(is_answered(n) for n in model.names(node)):
        return Truth.UNKNOWN
    return _leaf_truth(model.to_source(node), context)


def truth(expr: ExprRef, context: Mapping[str, Any], *, answered: set[str]) -> Truth:
    """Tri-state truth. UNKNOWN when any of ``expr.names`` (resolved for loop
    items) is not in ``answered``; otherwise evaluate with Jinja and apply
    Python truthiness to the result. Never raises for StrictUndefined: an
    undefined name here is a bug (InternalError).

    The answered check is applied per leaf under Kleene logic (DESIGN §5.3
    step 2), so a false outer conjunct closes the branch even when an inner
    gate is unanswered."""
    tree = _parsed(expr.src, _loop_vars(expr), False)
    return _tri(tree, context, lambda n: n in answered)


class LoopInfo:
    """What ``loop`` offers inside an item-scoped evaluation (1-based index)."""

    def __init__(self, index: int, length: int) -> None:
        self.index = index
        self.index0 = index - 1
        self.first = index == 1
        self.last = index == length
        self.length = length
        self.revindex = length - index + 1
        self.revindex0 = length - index


def truth_for_item(
    expr: ExprRef,
    context: Mapping[str, Any],
    *,
    answered: set[str],
    list_name: str,
    index: int,
    loop_var: str,
) -> Truth:
    """Item-scoped truth. ``expr.names`` use the loop variable
    (``item.due_date``); ``answered`` uses paths (``milestones[1].due_date``,
    1-based). Rewrites each ``<loop_var>.<attr>`` to
    ``<list_name>[<index>].<attr>`` for the answered check, then evaluates
    with ``context`` plus ``{loop_var: <item dict>, "loop": <loop info>}``."""
    prefix = loop_var + "."

    def is_answered(n: str) -> bool:
        if n.startswith(prefix):
            return f"{list_name}[{index}].{n[len(prefix):]}" in answered
        return n in answered

    tree = _parsed(expr.src, _loop_vars(expr) | {loop_var}, False)
    items = context.get(list_name)
    scoped = dict(context)
    if isinstance(items, (list, tuple)) and 1 <= index <= len(items):
        scoped[loop_var] = items[index - 1]
        scoped["loop"] = LoopInfo(index, len(items))
    else:
        scoped["loop"] = LoopInfo(index, max(index, 1))
    return _tri(tree, scoped, is_answered)


def value(expr: ExprRef, context: Mapping[str, Any]) -> Any:
    """Evaluate a computed value or rule check (all inputs answered)."""
    return _call(expr.src, context)


def reachable(
    compiled: CompiledTemplate, context: Mapping[str, Any], answered: set[str]
) -> dict[str, Truth]:
    """``when`` of every field (top level) -> Truth. Item fields are resolved
    per item by ``job.state`` with an item-scoped context."""
    return {
        name: (
            Truth.TRUE
            if spec.when is None
            else truth(spec.when, context, answered=answered)
        )
        for name, spec in compiled.fields.items()
    }
