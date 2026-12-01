"""Display wrappers: one context object that compares canonically and prints
in the author's format (DESIGN.md §5.2). Owner: WP-A1.

Every typed value in the render context is a wrapper (or a plain ``str`` for
text). Comparisons, ``in`` and truthiness use the canonical value; ``str()``
gives the display string. ``finalize`` is the environment's finalize hook.

Review copy (``mark``): ``str()`` of a wrapper is always the plain display, so
comparisons, ``|length`` and truthiness cannot see the mark. Only ``finalize``
(the last step before output) wraps a marked display in U+E000 ... U+E001.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from coquill_engine.errors import RenderError
from coquill_engine.values import fmt

#: Review-copy sentinels (``word/review.py`` turns the pair into a highlight).
MARK_START = ""
MARK_END = ""


class PendingGate(Exception):
    pass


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

    # -- comparison hooks, overridden per type -------------------------------

    def _operand(self, other: Any, ordering: bool) -> Any:
        """``other`` as something comparable with ``self._key()``, or
        ``NotImplemented``. ``ordering`` is True for < <= > >=."""
        return NotImplemented

    def _key(self) -> Any:
        return self.canonical

    # -- protocol ---------------------------------------------------------------

    def __str__(self) -> str:
        return self.display

    def __repr__(self) -> str:
        flag = ", mark" if self.mark else ""
        return f"{type(self).__name__}({self.canonical!r} -> {self.display!r}{flag})"

    def __bool__(self) -> bool:
        return bool(self._key())

    def __hash__(self) -> int:
        return hash(self._key())

    def __eq__(self, other: Any) -> Any:
        o = self._operand(other, False)
        return NotImplemented if o is NotImplemented else self._key() == o

    def __lt__(self, other: Any) -> Any:
        if isinstance(other, SkippedValue):
            return False  # a skipped value is falsy: no ordering holds
        o = self._operand(other, True)
        return NotImplemented if o is NotImplemented else self._key() < o

    def __le__(self, other: Any) -> Any:
        if isinstance(other, SkippedValue):
            return False  # a skipped value is falsy: no ordering holds
        o = self._operand(other, True)
        return NotImplemented if o is NotImplemented else self._key() <= o

    def __gt__(self, other: Any) -> Any:
        if isinstance(other, SkippedValue):
            return False  # a skipped value is falsy: no ordering holds
        o = self._operand(other, True)
        return NotImplemented if o is NotImplemented else self._key() > o

    def __ge__(self, other: Any) -> Any:
        if isinstance(other, SkippedValue):
            return False  # a skipped value is falsy: no ordering holds
        o = self._operand(other, True)
        return NotImplemented if o is NotImplemented else self._key() >= o


def _as_decimal(other: Any) -> Any:
    """A raw number (int, Decimal, float) as Decimal; anything else (bool and
    str included) is NotImplemented."""
    if isinstance(other, bool) or not isinstance(other, (int, float, Decimal)):
        return NotImplemented
    return fmt.to_decimal(other)


class DateValue(Value):
    """Compares on the date; equal to its ISO string too."""

    __slots__ = ()

    def __bool__(self) -> bool:
        return True

    def __hash__(self) -> int:
        return hash(self.canonical.isoformat())

    def _operand(self, other: Any, ordering: bool) -> Any:
        if isinstance(other, DateValue):
            return other.canonical
        if isinstance(other, dt.datetime):
            return NotImplemented
        if isinstance(other, dt.date):
            return other
        if isinstance(other, str):
            try:
                return fmt.parse_iso_date(other)
            except ValueError:
                return NotImplemented
        return NotImplemented


class MoneyValue(Value):
    """``canonical`` is (Decimal amount, currency str); compares on amount and
    refuses (TypeError) to compare different currencies."""

    __slots__ = ()

    def _key(self) -> Any:
        return self.canonical[0]

    def _operand(self, other: Any, ordering: bool) -> Any:
        if isinstance(other, MoneyValue):
            if other.canonical[1] != self.canonical[1]:
                raise TypeError(
                    f"cannot compare {self.canonical[1]} with {other.canonical[1]}"
                )
            return other.canonical[0]
        return _as_decimal(other)


class NumberValue(Value):
    __slots__ = ()

    def _operand(self, other: Any, ordering: bool) -> Any:
        if isinstance(other, NumberValue):
            return other.canonical
        return _as_decimal(other)


class BoolValue(Value):
    __slots__ = ()

    def _operand(self, other: Any, ordering: bool) -> Any:
        if ordering:
            return NotImplemented
        if isinstance(other, BoolValue):
            return other.canonical
        return other if isinstance(other, bool) else NotImplemented


class ChoiceValue(Value):
    """Compares by key; prints key unless the field's ``display`` is ``label``."""

    __slots__ = ()

    def _operand(self, other: Any, ordering: bool) -> Any:
        if ordering:
            return NotImplemented
        if isinstance(other, ChoiceValue):
            return other.canonical
        return str(other) if isinstance(other, str) else NotImplemented


class TextValue(str):
    """Text, text_block and email values: a ``str`` subclass (so string
    filters and ``in`` work) carrying ``mark`` for the review copy. The string
    content never includes the sentinels; ``finalize`` adds them."""

    __slots__ = ("mark",)

    def __new__(cls, value: object = "", mark: bool = False) -> "TextValue":
        obj = super().__new__(cls, value)
        obj.mark = mark
        return obj

    def __getnewargs__(self) -> tuple[str, bool]:  # copy / pickle keep the mark
        return (str.__str__(self), self.mark)


class SkippedValue(Value):
    """A skipped optional field, or an optional field still unanswered when
    review was reached (auto-skipped). Falsy; prints the empty string;
    every comparison with it (== != < <= > >=, in) is False, itself
    included, with one exception (DESIGN §24 RC2): it equals ``''``, so
    ``x == ''`` is true and ``x != ''`` false when ``x`` is skipped. Never
    None."""

    __slots__ = ()

    def __init__(
        self, canonical: Any = None, display: str = "", *, mark: bool = False
    ) -> None:
        super().__init__(None, "", mark=mark)

    def __bool__(self) -> bool:
        return False

    def __hash__(self) -> int:
        return hash("")  # equal to '' (RC2), so it hashes like it

    def _operand(self, other: Any, ordering: bool) -> Any:
        if not ordering and isinstance(other, SkippedValue):
            return None
        return NotImplemented

    def _key(self) -> Any:
        return None

    def __lt__(self, other: Any) -> Any:
        return False

    __le__ = __gt__ = __ge__ = __lt__

    def __eq__(self, other: Any) -> Any:
        # every comparison with a skipped value is false, except that it
        # equals the empty string (§24 RC2)
        return isinstance(other, str) and str.__str__(other) == ""

    def __ne__(self, other: Any) -> Any:
        return False  # never unequal: not to '', not to anything else


class PendingValue(Value):
    """Draft mode only: prints ``[PENDING: <label>]``; any comparison or truth
    test raises ``PendingGate`` (finish --draft then lists it as a gap)."""

    __slots__ = ()

    def _gate(self) -> PendingGate:
        return PendingGate(self.display)

    def __bool__(self) -> bool:
        raise self._gate()

    def __hash__(self) -> int:
        return hash(("pending", self.display))

    def __eq__(self, other: Any) -> Any:
        raise self._gate()

    def __lt__(self, other: Any) -> Any:
        raise self._gate()

    __le__ = __gt__ = __ge__ = __lt__


def pending(label: str, *, mark: bool = False) -> PendingValue:
    """The draft placeholder for a field: prints ``[PENDING: <label>]``."""
    return PendingValue(None, f"[PENDING: {label}]", mark=mark)


def skipped(*, mark: bool = False) -> SkippedValue:
    return SkippedValue(None, "", mark=mark)


def _marked(text: str, mark: bool) -> str:
    return MARK_START + text + MARK_END if mark and text else text


def finalize(obj: Any) -> Any:
    """Environment ``finalize``: wrappers -> display (+ sentinels if marked);
    None -> raises (a None reaching output is a bug, never a blank).

    A skipped value prints ``""`` (never sentinels around nothing). Raw
    Python values that reach output (computed values) print in the default
    format: bool ``Yes``/``No``, plain numbers (only a NumberValue gets separators), dates as
    ``d MMMM yyyy``. A list, tuple, dict or set is never printed (TypeError).
    Anything else (a Jinja ``Undefined``) is returned for Jinja to deal with."""
    if obj is None:
        raise RenderError(
            "a missing value (None) reached the output",
            hint="a field or computed value has no value; this is a bug, not a blank",
        )
    if isinstance(obj, Value):
        return _marked(obj.display, obj.mark)
    if isinstance(obj, TextValue):
        return _marked(str.__str__(obj), obj.mark)
    if isinstance(obj, str):
        return obj
    if isinstance(obj, bool):
        return "Yes" if obj else "No"
    if isinstance(obj, int):
        return str(obj)  # Jinja built-ins (length, loop.index): plain digits
    if isinstance(obj, Decimal):
        return format(obj, "f")  # never an exponent; no separators
    if isinstance(obj, float):
        return str(obj)
    if isinstance(obj, dt.datetime):
        raise TypeError("a date-time cannot be printed; use a date")
    if isinstance(obj, dt.date):
        return fmt.format_date(obj)
    if isinstance(obj, (list, tuple, dict, set, frozenset)):
        raise TypeError(f"a {type(obj).__name__} cannot be printed directly")
    return obj


def _as_date(canonical: Any) -> dt.date:
    if isinstance(canonical, dt.datetime):
        raise TypeError("a date-time is not a date")
    if isinstance(canonical, dt.date):
        return canonical
    return fmt.parse_iso_date(str(canonical))


def _as_money(canonical: Any) -> tuple[Decimal, str]:
    if isinstance(canonical, dict):
        return fmt.to_decimal(canonical["amount"]), str(canonical["currency"])
    amount, currency = canonical
    return fmt.to_decimal(amount), str(currency)


def validate_format(spec_type: str, fmt_text: str | None) -> str | None:
    """None when ``fmt_text`` is usable for the type, else the reason it is
    not (the compiler turns this into a finding)."""
    if fmt_text is None:
        return None
    try:
        if spec_type == "date":
            fmt.format_date(dt.date(2026, 12, 5), fmt_text)
        elif spec_type == "money":
            fmt.format_money(Decimal(1), "SGD", fmt_text)
        elif spec_type == "number":
            fmt.format_number(Decimal(1), fmt_text)
    except ValueError as exc:
        return str(exc)
    return None


def wrap(
    spec_type: str,
    canonical: Any,
    *,
    fmt: str | None,
    label: str,
    display_mode: str | None = None,
    mark: bool = False,
    choices: Any = None,
) -> Any:
    """Build the wrapper for a canonical value. Text returns ``TextValue``.

    ``canonical`` is the job-file JSON form (ISO date string, decimal string,
    ``{"amount", "currency"}``, bool, key, text); Python objects (``date``,
    ``Decimal``, ``(Decimal, currency)``) are accepted too. ``fmt`` is the
    field's ``format``. ``display_mode="label"`` on a choice prints the
    choice's label and needs ``choices`` (``spec.choices``); a key outside
    ``choices`` (an open choice) prints as the key. Besides the schema types,
    ``spec_type`` may be ``"skipped"`` or ``"pending"`` (``label`` is then the
    field's label)."""
    # the parameter ``fmt`` shadows the module; use the helpers by their
    # module-level aliases
    return _wrap(spec_type, canonical, fmt, label, display_mode, mark, choices)


def _wrap(
    spec_type: str,
    canonical: Any,
    fmt_text: str | None,
    label: str,
    display_mode: str | None,
    mark: bool,
    choices: Any,
) -> Any:
    if spec_type in ("text", "text_block", "email"):
        return TextValue(str(canonical), mark)
    if spec_type == "skipped":
        return skipped(mark=mark)
    if spec_type == "pending":
        return pending(label, mark=mark)
    if spec_type == "number":
        number = fmt.to_decimal(canonical)
        return NumberValue(number, fmt.format_number(number, fmt_text), mark=mark)
    if spec_type == "money":
        amount, currency = _as_money(canonical)
        amount = fmt.quantize_cents(amount)
        text = fmt.format_money(amount, currency, fmt_text or "code")
        return MoneyValue((amount, currency), text, mark=mark)
    if spec_type == "date":
        day = _as_date(canonical)
        return DateValue(
            day, fmt.format_date(day, fmt_text or fmt.DEFAULT_DATE_FORMAT), mark=mark
        )
    if spec_type == "boolean":
        if isinstance(canonical, str) and canonical in ("true", "false"):
            canonical = canonical == "true"
        if not isinstance(canonical, bool):
            raise TypeError(f"a boolean value must be true or false, got {canonical!r}")
        return BoolValue(canonical, "Yes" if canonical else "No", mark=mark)
    if spec_type == "choice":
        key = str(canonical)
        shown = key
        if display_mode == "label":
            if choices is None:
                raise ValueError("display: label needs the field's choices")
            for choice in choices:
                if choice.key == key:
                    shown = choice.label
                    break
        return ChoiceValue(key, shown, mark=mark)
    if spec_type == "list":
        return canonical
    raise ValueError(f"unknown value type {spec_type!r}")
