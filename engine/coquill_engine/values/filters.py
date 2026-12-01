"""The fixed filter set (ENG-10). Owner: WP-A1.

Exactly these names exist in the environment; any other filter is TPL006.
Every filter accepts wrappers (unwrapping to canonical) and raw values. When
its input carried ``mark=True`` (review copy) the result is a marked
``TextValue`` too, so highlighted values stay highlighted through filters
(DESIGN.md §5.2).

Placeholders pass through: a ``SkippedValue`` prints ``""`` from every
printing filter (``length`` gives 0), a ``PendingValue`` prints its
``[PENDING: label]`` (``length`` raises ``PendingGate``). ``None`` is a bug and
raises. A filter that cannot read its input raises ``TypeError`` or
``ValueError`` (a render error), never prints a guess.
"""

from __future__ import annotations

import datetime as dt
import functools
import re
import unicodedata
from decimal import Decimal
from typing import Any, Callable

from coquill_engine.values import fmt as fx
from coquill_engine.values.display import (
    MoneyValue,
    NumberValue,
    PendingGate,
    PendingValue,
    SkippedValue,
    TextValue,
    Value,
)


def _is_marked(value: Any) -> bool:
    return isinstance(value, (Value, TextValue)) and bool(value.mark)


def _out(text: str, mark: bool) -> str:
    return TextValue(text, True) if mark else text


def _printing(func: Callable[..., str]) -> Callable[..., str]:
    """Placeholder pass-through, None refusal and mark propagation."""

    @functools.wraps(func)
    def wrapper(value: Any, *args: Any, **kwargs: Any) -> str:
        if value is None:
            raise TypeError(f"filter {func.__name__[2:]!r} got no value (None)")
        if isinstance(value, SkippedValue):
            return ""
        if isinstance(value, PendingValue):
            return _out(value.display, value.mark)
        return _out(func(value, *args, **kwargs), _is_marked(value))

    return wrapper


def _canon(value: Any) -> Any:
    return value.canonical if isinstance(value, Value) else value


def _text_of(value: Any) -> str:
    """The string a text filter works on: display for wrappers."""
    if isinstance(value, Value):
        return value.display
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float, Decimal)):
        return fx.format_number(fx.to_decimal(value))
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return fx.format_date(value)
    raise TypeError(f"cannot use a {type(value).__name__} as text")


def _date_of(value: Any) -> dt.date:
    c = _canon(value)
    if isinstance(c, dt.datetime):
        raise TypeError("expected a date, got a date-time")
    if isinstance(c, dt.date):
        return c
    if isinstance(c, str):
        return fx.parse_iso_date(c)
    raise TypeError(f"expected a date, got {type(c).__name__}")


def _number_of(value: Any) -> Decimal:
    c = _canon(value)
    if isinstance(c, tuple):  # money
        c = c[0]
    if isinstance(c, dict):
        c = c["amount"]
    return fx.to_decimal(c)


def _money_of(value: Any) -> tuple[Decimal, str | None]:
    c = _canon(value)
    if isinstance(c, dict):
        return fx.to_decimal(c["amount"]), str(c["currency"])
    if isinstance(c, tuple) and len(c) == 2:
        return fx.to_decimal(c[0]), str(c[1])
    return fx.to_decimal(c), None


@_printing
def f_date(value: Any, fmt: str = fx.DEFAULT_DATE_FORMAT) -> str:
    """LDML subset: d dd M MM MMM MMMM yy yyyy EEEE; literal text in quotes."""
    return fx.format_date(_date_of(value), fmt)


@_printing
def f_iso(value: Any) -> str:
    return _date_of(value).isoformat()


@_printing
def f_money(value: Any, style: str = "code") -> str:
    """style: code (``SGD 48,000.00``) | symbol (``S$48,000.00``) | plain (``48,000.00``) | whole (``48,000``)."""
    amount, currency = _money_of(value)
    return fx.format_money(amount, currency, style)


@_printing
def f_in_words(value: Any, style: str = "plain") -> str:
    """Amount in words: ``forty-eight thousand``; style ``money`` adds the
    currency name and cents (``forty-eight thousand Singapore dollars``)."""
    if style == "plain":
        number = _number_of(value)
        if isinstance(_canon(value), (tuple, dict)):  # money: no trailing .00
            number = fx.quantize_cents(number).normalize()
            number = (
                number.quantize(Decimal(1))
                if number == number.to_integral_value()
                else number
            )
        return fx.decimal_words(number)
    if style == "money":
        amount, currency = _money_of(value)
        if currency is None:
            raise ValueError("in_words style 'money' needs a money value")
        return fx.money_words(amount, currency)
    raise ValueError(f"unknown in_words style {style!r}; use 'plain' or 'money'")


@_printing
def f_ordinal(value: Any, style: str = "suffix") -> str:
    """``1st`` (suffix) | ``first`` (words)."""
    number = _number_of(value)
    if number != number.to_integral_value() or number < 0:
        raise ValueError(f"ordinal needs a whole number from 0 up, got {number}")
    n = int(number)
    if style == "suffix":
        return fx.ordinal_suffix(n)
    if style == "words":
        return fx.ordinal_words(n)
    raise ValueError(f"unknown ordinal style {style!r}; use 'suffix' or 'words'")


@_printing
def f_plural(count: Any, singular: str, plural: str) -> str:
    """Count may be a number or a list (its length)."""
    c = _canon(count)
    if isinstance(c, (list, tuple)):
        n: Decimal = Decimal(len(c))
    else:
        n = _number_of(count)
    return singular if abs(n) == 1 else plural


def _join_text(item: Any) -> str | None:
    """Display text of one list item; None for a skipped one."""
    if item is None:
        raise TypeError("filter 'join' got a missing value (None) in the list")
    if isinstance(item, SkippedValue):
        return None
    return _text_of(item)


def f_join(
    value: Any, sep: str = ", ", last: str | None = None, attribute: str | None = None
) -> str:
    """Superset of Jinja's join: ``last`` joins the final pair (``" and "``)."""
    if value is None:
        raise TypeError("filter 'join' got no value (None)")
    if isinstance(value, SkippedValue):
        return ""
    if isinstance(value, (str, Value, dict)) or not hasattr(value, "__iter__"):
        raise TypeError("filter 'join' needs a list")
    parts: list[str] = []
    mark = False
    for item in value:
        if attribute is not None:
            item = (
                item[attribute] if isinstance(item, dict) else getattr(item, attribute)
            )
        mark = mark or _is_marked(item)
        text = _join_text(item)
        if text is not None:
            parts.append(text)
    if not parts:
        return ""
    if last is not None and len(parts) > 1:
        text = sep.join(parts[:-1]) + last + parts[-1]
    else:
        text = sep.join(parts)
    return _out(text, mark)


def f_length(value: Any) -> int:
    if value is None:
        raise TypeError("filter 'length' got no value (None)")
    if isinstance(value, SkippedValue):
        return 0
    if isinstance(value, PendingValue):
        raise PendingGate(value.display)
    if isinstance(value, Value):
        return len(value.display)
    return len(value)


_SLUG_MAP = str.maketrans(
    {
        "ß": "ss",
        "æ": "ae",
        "Æ": "AE",
        "ø": "o",
        "Ø": "O",
        "đ": "d",
        "ł": "l",
        "Ł": "L",
        "Đ": "D",
    }
)


@_printing
def f_slug(value: Any) -> str:
    """For naming patterns: lowercase ASCII, ``-`` separated, <= 60 chars."""
    text = unicodedata.normalize("NFKD", _text_of(value).translate(_SLUG_MAP))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60].rstrip("-")


@_printing
def f_upper(value: Any) -> str:
    return _text_of(value).upper()


@_printing
def f_lower(value: Any) -> str:
    return _text_of(value).lower()


@_printing
def f_capitalize(value: Any) -> str:
    """Like ``str.capitalize`` (and Jinja's): first letter up, the rest down."""
    return _text_of(value).capitalize()


_TITLE_SPLIT = re.compile(r"([-\s({\[<]+)")


@_printing
def f_title(value: Any) -> str:
    """Like Jinja's ``title``: each word capitalised, the rest lower-cased,
    but ``don't`` stays ``Don't`` (unlike ``str.title``)."""
    parts = _TITLE_SPLIT.split(_text_of(value))
    return "".join(p[:1].upper() + p[1:].lower() for p in parts)


@_printing
def f_trim(value: Any) -> str:
    return _text_of(value).strip()


#: name -> function.
FILTERS: dict[str, Callable[..., Any]] = {
    "date": f_date,
    "iso": f_iso,
    "money": f_money,
    "in_words": f_in_words,
    "ordinal": f_ordinal,
    "plural": f_plural,
    "join": f_join,
    "length": f_length,
    "slug": f_slug,
    "upper": f_upper,
    "lower": f_lower,
    "title": f_title,
    "capitalize": f_capitalize,
    "trim": f_trim,
}

#: Filters whose use implies a type (compiler type inference).
#: Result class of every filter (DESIGN §23 RB3): ``text``, ``number``,
#: ``list`` or ``same`` (as its input). The compiler classes a filtered
#: comparison side from here; every key of :data:`FILTERS` must be present.
RESULT_CLASS: dict[str, str] = {
    "date": "text",
    "iso": "text",
    "money": "text",
    "in_words": "text",
    "ordinal": "text",
    "plural": "text",
    "join": "text",
    "length": "number",
    "slug": "text",
    "upper": "text",
    "lower": "text",
    "title": "text",
    "capitalize": "text",
    "trim": "text",
}

TYPE_FILTERS = {"date": "date", "iso": "date", "money": "money", "in_words": "number"}
