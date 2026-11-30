"""Locale-aware parsing to canonical values (ENG-6). Owner: WP-A1.

4.0 supports one locale set: en-SG (day-month order, comma thousands, "." decimal)
plus ISO 8601 dates everywhere. Ambiguity is never guessed silently: the result
is ``confirm`` with a reason, and the canonical value is the en-SG reading.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import FieldSpec


@dataclass
class ParseResult:
    """``status``: ok | confirm | rejected. ``value`` canonical (None if rejected).
    ``display`` the value in the field's display format (for echo).
    ``reason`` for confirm/rejected; ``suggestions`` e.g. choice keys."""

    status: str
    value: Any
    display: str | None = None
    reason: str | None = None
    suggestions: list[str] | None = None


def parse_value(
    spec: FieldSpec, text: str, *, today: dt.date, locale: str = "en-SG"
) -> ParseResult:
    """Normalise (``values.normalise``) then parse ``text`` for ``spec.type``.

    Contract highlights (full table DESIGN.md §8.2):
    * date: ISO ``2026-12-05`` ok; ``5 December 2026``/``Dec 5, 2026`` ok;
      ``5/12/2026`` and ``5/12`` -> 2026-12-05, confirm ("read as day/month");
      missing year -> current year, confirm; ``today`` -> ``today`` (ok, display
      shows the concrete date); other relative words -> rejected ("give a date").
    * money: ``SGD 48,000``, ``S$48,000.50``, ``48000`` (currency from
      ``spec.currency``; none -> confirm); ``$`` alone -> confirm (which dollar);
      ``1.000,50`` / ``1,00,000`` -> confirm.
    * boolean: yes/no/y/n/true/false/1/0 (case-insensitive) only for boolean
      fields. Text fields never coerce (D6).
    * choice: key or label, case/space-insensitive; else rejected with keys.
    * text: one line; text_block keeps line breaks; email: one ``@``, domain lower-cased.
    """
    raise not_implemented("parse_value")


def resolve_default(spec: FieldSpec, *, today: dt.date) -> Any:
    """Canonical default (``today`` resolved), or None."""
    raise not_implemented("resolve_default")
