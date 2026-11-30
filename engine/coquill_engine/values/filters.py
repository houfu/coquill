"""The fixed filter set (ENG-10). Owner: WP-A1.

Exactly these names exist in the environment; any other filter is TPL006.
Every filter accepts wrappers (unwrapping to canonical) and raw values. When
its input carried ``mark=True`` (review copy) the result is a marked
``TextValue`` too, so highlighted values stay highlighted through filters
(DESIGN.md §5.2).
"""

from __future__ import annotations

from typing import Any, Callable

from coquill_engine.errors import not_implemented


def f_date(value: Any, fmt: str = "d MMMM yyyy") -> str:
    """LDML subset: d dd M MM MMM MMMM yy yyyy EEEE; literal text in quotes."""
    raise not_implemented("filter date")


def f_iso(value: Any) -> str:
    raise not_implemented("filter iso")


def f_money(value: Any, style: str = "code") -> str:
    """style: code (``SGD 48,000.00``) | symbol (``S$48,000.00``) | plain (``48,000.00``) | whole (``48,000``)."""
    raise not_implemented("filter money")


def f_in_words(value: Any, style: str = "plain") -> str:
    """Amount in words: ``forty-eight thousand``; style ``money`` adds the
    currency name and cents (``forty-eight thousand Singapore dollars``)."""
    raise not_implemented("filter in_words")


def f_ordinal(value: Any, style: str = "suffix") -> str:
    """``1st`` (suffix) | ``first`` (words)."""
    raise not_implemented("filter ordinal")


def f_plural(count: Any, singular: str, plural: str) -> str:
    """Count may be a number or a list (its length)."""
    raise not_implemented("filter plural")


def f_join(
    value: Any, sep: str = ", ", last: str | None = None, attribute: str | None = None
) -> str:
    """Superset of Jinja's join: ``last`` joins the final pair (``" and "``)."""
    raise not_implemented("filter join")


def f_length(value: Any) -> int:
    raise not_implemented("filter length")


def f_slug(value: Any) -> str:
    """For naming patterns: lowercase ASCII, ``-`` separated, <= 60 chars."""
    raise not_implemented("filter slug")


#: name -> function. ``upper``, ``lower``, ``title``, ``capitalize`` and
#: ``trim`` are thin str wrappers implemented by the builder.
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
    "upper": str.upper,
    "lower": str.lower,
    "title": str.title,
    "capitalize": str.capitalize,
    "trim": str.strip,
}

#: Filters whose use implies a type (compiler type inference).
TYPE_FILTERS = {"date": "date", "iso": "date", "money": "money", "in_words": "number"}
