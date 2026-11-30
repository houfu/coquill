"""Display wrappers: one context object that compares canonically and prints
in the author's format (DESIGN.md §5.2). Owner: WP-A1.

Every typed value in the render context is a wrapper (or a plain ``str`` for
text). Comparisons, ``in`` and truthiness use the canonical value; ``str()``
gives the display string. ``finalize`` is the environment's finalize hook.
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import not_implemented


class Value:
    """Base wrapper. ``canonical`` (the JSON canonical value as a Python
    object: date, Decimal, bool, str), ``display`` (str). Implements
    ``__eq__``/``__lt__``... against wrappers and raw canonical/str literals,
    ``__bool__``, ``__hash__``, ``__str__`` -> display. Never ``__html__``,
    so autoescape escapes the display string."""

    __slots__ = ("canonical", "display", "mark")

    def __init__(self, canonical: Any, display: str, *, mark: bool = False) -> None:
        self.canonical = canonical
        self.display = display
        self.mark = mark  # review copy: wrap display in U+E000 ... U+E001


class DateValue(Value):
    __slots__ = ()


class MoneyValue(Value):
    """``canonical`` is (Decimal amount, currency str); compares on amount and
    refuses (TypeError) to compare different currencies."""

    __slots__ = ()


class NumberValue(Value):
    __slots__ = ()


class BoolValue(Value):
    __slots__ = ()


class ChoiceValue(Value):
    """Compares by key; prints key unless the field's ``display`` is ``label``."""

    __slots__ = ()


class TextValue(str):
    """Text, text_block and email values: a ``str`` subclass (so string
    filters and ``in`` work) carrying ``mark`` for the review copy."""

    mark: bool = False


class SkippedValue(Value):
    """A skipped optional field, or an optional field still unanswered when
    review was reached (auto-skipped). Falsy; prints the empty string;
    compares equal only to another SkippedValue. Never None."""

    __slots__ = ()


class PendingValue(Value):
    """Draft mode only: prints ``[PENDING: <label>]``; any comparison or truth
    test raises ``PendingGate`` (finish --draft then lists it as a gap)."""

    __slots__ = ()


class PendingGate(Exception):
    pass


def finalize(obj: Any) -> Any:
    """Environment ``finalize``: wrappers -> display (+ sentinels if marked);
    None -> raises (a None reaching output is a bug, never a blank)."""
    raise not_implemented("finalize")


def wrap(
    spec_type: str,
    canonical: Any,
    *,
    fmt: str | None,
    label: str,
    display_mode: str | None = None,
    mark: bool = False,
) -> Any:
    """Build the wrapper for a canonical value. Text returns ``TextValue``."""
    raise not_implemented("wrap")
