"""Locale-aware parsing to canonical values (ENG-6). Owner: WP-A1.

4.0 supports one locale set: en-SG (day-month order, comma thousands, "." decimal)
plus ISO 8601 dates everywhere. Ambiguity is never guessed silently: the result
is ``confirm`` with a reason, and the canonical value is the en-SG reading.

Canonical forms in ``ParseResult.value`` are the job-file JSON forms
(DESIGN.md §8.1): text ``str``; number decimal ``str``; money
``{"amount": "48000.00", "currency": "SGD"}``; date ``"YYYY-MM-DD"``;
boolean ``bool``; choice key ``str``. ``display.wrap`` turns them into
wrappers.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from coquill_engine.errors import EncodingRefused
from coquill_engine.schema.common import FieldType
from coquill_engine.schema.compiled import FieldSpec
from coquill_engine.values import display as dsp
from coquill_engine.values import fmt, locale as loc
from coquill_engine.values.normalise import normalise
from coquill_engine.values.types import MAX_VALUE_CHARS

#: Largest integer part of a number or an amount (digits).
MAX_INTEGER_DIGITS = 18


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


class _Reject(Exception):
    def __init__(self, reason: str, suggestions: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.suggestions = suggestions


_Outcome = tuple[Any, list[str]]  # canonical value, reasons to confirm (empty = ok)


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

    Any ``locale`` other than en-SG parses as en-SG (the compiler lints it).
    """
    ftype = spec.type
    if not isinstance(text, str):
        return ParseResult("rejected", None, reason="a value must be text")
    if len(text) > MAX_VALUE_CHARS:
        return ParseResult(
            "rejected",
            None,
            reason=f"value is longer than {MAX_VALUE_CHARS:,} characters",
        )
    try:
        norm = normalise(text, ftype)
    except EncodingRefused:
        return ParseResult("rejected", None, reason="encoding loss: re-send via --in")
    clean = norm.text
    if not clean:
        return ParseResult(
            "rejected",
            None,
            reason="empty value; use !skip for 'not given' or !pending for 'not yet'",
        )
    handler = _HANDLERS.get(ftype)
    if handler is None:
        return ParseResult(
            "rejected", None, reason="a list is filled item by item (name[+].field)"
        )
    try:
        value, reasons = handler(spec, clean, today)
    except _Reject as rej:
        return ParseResult(
            "rejected", None, reason=rej.reason, suggestions=rej.suggestions
        )
    if norm.encoding_suspect:
        reasons = reasons + ["possible encoding loss: re-send via --in"]
    return ParseResult(
        "confirm" if reasons else "ok",
        value,
        display=_display(spec, value),
        reason="; ".join(reasons) if reasons else None,
    )


def _display(spec: FieldSpec, value: Any) -> str:
    kwargs: dict[str, Any] = dict(
        label=spec.label, display_mode=spec.display, choices=spec.choices
    )
    try:
        return str(dsp.wrap(spec.type.value, value, fmt=spec.format, **kwargs))
    except ValueError:  # an author format we cannot use: echo the default
        return str(dsp.wrap(spec.type.value, value, fmt=None, **kwargs))


# --- text, email ----------------------------------------------------------------


def _parse_text(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    return text, []


_EMAIL_LOCAL = re.compile(r"[^\s@]+")
_EMAIL_LABEL = re.compile(r"[^\s@.]+")


def _parse_email(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    if text.count("@") != 1:
        raise _Reject("an email address has exactly one @")
    local, domain = text.split("@")
    if not _EMAIL_LOCAL.fullmatch(local):
        raise _Reject("the part before @ is empty or has spaces")
    labels = domain.split(".")
    if len(labels) < 2 or not all(_EMAIL_LABEL.fullmatch(p) for p in labels):
        raise _Reject("the part after @ needs a dot, as in example.com")
    return f"{local}@{domain.lower()}", []


# --- boolean, choice --------------------------------------------------------------

_YES = frozenset({"yes", "y", "true", "1"})
_NO = frozenset({"no", "n", "false", "0"})


def _parse_boolean(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    word = text.lower()
    if word in _YES:
        return True, []
    if word in _NO:
        return False, []
    raise _Reject("answer yes or no", ["yes", "no"])


def _fold(text: str) -> str:
    return re.sub(r"[\s_]+", " ", text.casefold()).strip()


def _parse_choice(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    keys = [c.key for c in spec.choices]
    wanted = _fold(text)
    by_key = [c.key for c in spec.choices if _fold(c.key) == wanted]
    if len(by_key) == 1:
        return by_key[0], []
    by_label = [c.key for c in spec.choices if _fold(c.label) == wanted]
    found = list(dict.fromkeys(by_key + by_label))
    if len(found) == 1:
        return found[0], []
    if found:
        raise _Reject(f"{text!r} matches more than one choice", found)
    close = difflib.get_close_matches(wanted, [_fold(k) for k in keys], n=3)
    ordered = [k for k in keys if _fold(k) in close] + [
        k for k in keys if _fold(k) not in close
    ]
    raise _Reject(
        "not one of the choices" if keys else "this field has no choices defined",
        ordered,
    )


# --- numbers and money ---------------------------------------------------------------

_PLAIN = re.compile(r"[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
_THREE_DECIMALS = re.compile(r"[0-9]{1,3}\.[0-9]{3}")
_COMMAS = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?")
_EUROPEAN = re.compile(r"[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+")
_INDIAN = re.compile(r"[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}(?:\.[0-9]+)?")
_DECIMAL_COMMA = re.compile(r"[0-9]+,[0-9]{1,2}")


def _parse_digits(text: str) -> tuple[Decimal, list[str]]:
    """The digits of an unsigned amount; en-SG reading, odd forms flagged."""
    notes: list[str] = []
    if _THREE_DECIMALS.fullmatch(text):
        # "48.000": en-SG says forty-eight, much of Europe says forty-eight thousand
        clean = text
        notes.append(
            f"{text} read with '.' as the decimal point ({clean}); "
            f"if '.' is a thousands separator it is {text.replace('.', ',')}"
        )
    elif _PLAIN.fullmatch(text):
        clean = text
    elif _COMMAS.fullmatch(text):
        clean = text.replace(",", "")
    elif _EUROPEAN.fullmatch(text):
        clean = text.replace(".", "").replace(",", ".")
        notes.append(
            f"{text} uses '.' for thousands and ',' for the decimal point; "
            f"read as {clean} (en-SG writes {_en_sg(clean)})"
        )
    elif _INDIAN.fullmatch(text):
        clean = text.replace(",", "")
        notes.append(
            f"digit grouping {text} read as {_en_sg(clean)} (en-SG groups by three)"
        )
    elif _DECIMAL_COMMA.fullmatch(text):
        clean = text.replace(",", ".")
        notes.append(f"{text}: ',' read as the decimal point, {clean}")
    else:
        raise _Reject(f"cannot read {text!r} as an amount")
    if len(clean.partition(".")[0].lstrip("0")) > MAX_INTEGER_DIGITS:
        raise _Reject(f"amount too large (more than {MAX_INTEGER_DIGITS} digits)")
    return Decimal(clean), notes


def _en_sg(plain: str) -> str:
    return fmt.format_number(Decimal(plain))


_MINUS = "-−"
_CURRENCY = r"(?:US\$|S\$|A\$|C\$|HK\$|NZ\$|RM|£|€|\$|[A-Za-z]{3})"
_MONEY_RE = re.compile(
    rf"(?P<n1>[{_MINUS}])?\s*(?P<c1>{_CURRENCY})?\s*(?P<n2>[{_MINUS}])?\s*"
    rf"(?P<num>[0-9][0-9.,]*|\.[0-9]+)\s*(?P<c2>[A-Za-z]{{3}})?",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(rf"(?P<n1>[{_MINUS}])?\s*(?P<num>[0-9][0-9.,]*|\.[0-9]+)")


def _signed(match: re.Match[str], text: str, notes: list[str]) -> bool:
    """Is the amount negative? Parentheses count (and are flagged)."""
    negative = bool(match.groupdict().get("n1")) + bool(match.groupdict().get("n2"))
    if text.startswith("(") and text.endswith(")"):
        negative += 1
        notes.append("(parentheses) read as a negative amount")
    if negative > 1:
        raise _Reject("more than one minus sign")
    return bool(negative)


def _strip_parens(text: str) -> str:
    if text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip()
    return text


def _parse_number(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    body = _strip_parens(text)
    m = _NUMBER_RE.fullmatch(body)
    if not m:
        raise _Reject(f"cannot read {text!r} as a number")
    amount, notes = _parse_digits(m.group("num"))
    if _signed(m, text, notes):
        amount = -amount
    if len(format(amount, "f").partition(".")[2]) > MAX_INTEGER_DIGITS:
        raise _Reject("too many decimal places")
    return _canonical_number(amount), notes


def _canonical_number(amount: Decimal) -> str:
    return "0" if amount == 0 else format(amount, "f")


def _currency_of(token: str, notes: list[str], spec: FieldSpec) -> str | None:
    """Code for a typed currency token, or None for a bare ``$``."""
    upper = token.upper()
    if upper == "$":
        return None
    if upper in loc.CURRENCY_SYMBOLS:
        return loc.CURRENCY_SYMBOLS[upper]
    if token in loc.CURRENCY_SYMBOLS:  # £ €
        return loc.CURRENCY_SYMBOLS[token]
    if upper in loc.KNOWN_CURRENCIES:
        return upper
    raise _Reject(f"unknown currency {token!r}", sorted(loc.KNOWN_CURRENCIES))


def _parse_money(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    body = _strip_parens(text)
    m = _MONEY_RE.fullmatch(body)
    if not m:
        raise _Reject(f"cannot read {text!r} as an amount of money")
    if m.group("c1") and m.group("c2"):
        raise _Reject("two currencies given")
    amount, notes = _parse_digits(m.group("num"))
    if _signed(m, text, notes):
        amount = -amount
    token = m.group("c1") or m.group("c2")
    field_currency = spec.currency.upper() if spec.currency else None
    currency: str | None
    if token is None:
        currency = field_currency
        if currency is None:
            currency = "SGD"
            notes.append("currency assumed SGD")
    else:
        currency = _currency_of(token, notes, spec)
        if currency is None:  # a bare dollar sign
            currency = (
                field_currency if field_currency in loc.DOLLAR_CURRENCIES else "SGD"
            )
            notes.append(f"which dollar? assumed {currency}")
    if field_currency and currency != field_currency and token is not None:
        if token != "$":
            notes.append(
                f"currency {currency} differs from the field's {field_currency}"
            )
    if amount != fmt.quantize_cents(amount):
        raise _Reject("money has at most 2 decimal places")
    amount = fmt.quantize_cents(amount)
    return {"amount": format(amount, "f"), "currency": currency}, notes


# --- dates --------------------------------------------------------------------------

_MONTHS = {name.lower(): i for i, name in enumerate(loc.MONTH_NAMES, 1)}
_MONTHS.update({name[:3].lower(): i for i, name in enumerate(loc.MONTH_NAMES, 1)})
_MONTHS["sept"] = 9
_RELATIVE = re.compile(
    r"\b(today|tomorrow|yesterday|next|last|this|ago|week|weeks|month|months|year|"
    r"years|end|start|beginning|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday|tonight|now|soon|later|earlier|before|after)\b",
    re.IGNORECASE,
)
_ISO = re.compile(r"([0-9]{4})([-/.])([0-9]{1,2})\2([0-9]{1,2})")
_NUMERIC_DMY = re.compile(r"([0-9]{1,2})([-/.])([0-9]{1,2})\2([0-9]{2}|[0-9]{4})")
_NUMERIC_DM = re.compile(r"([0-9]{1,2})([-/.])([0-9]{1,2})")
_DAY_MONTH = re.compile(
    r"([0-9]{1,2})(?:st|nd|rd|th)?[\s\-/.]*([A-Za-z]{3,9})\.?,?"
    r"(?:[\s\-/.]*([0-9]{2}|[0-9]{4}))?",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    r"([A-Za-z]{3,9})\.?\s+([0-9]{1,2})(?:st|nd|rd|th)?"
    r"(?:(?:\s*,\s*|\s+)([0-9]{2}|[0-9]{4}))?",
    re.IGNORECASE,
)


def _expand_year(two_digits: int, today: dt.date) -> int:
    """The year within 50 years before to 49 after ``today`` that ends in
    ``two_digits`` (today 2026: 26 -> 2026, 76 -> 1976, 75 -> 2075)."""
    low = today.year - 50
    return low + (two_digits - low) % 100


def _make_date(day: int, month: int, year: int) -> dt.date:
    if not 1000 <= year <= 9999:
        raise _Reject(f"year {year} is out of range")
    try:
        return dt.date(year, month, day)
    except ValueError:
        name = loc.MONTH_NAMES[month - 1] if 1 <= month <= 12 else str(month)
        raise _Reject(f"{day} {name} {year} is not a real date") from None


def _read_as(day: dt.date) -> str:
    return f"read as {fmt.format_date(day)}"


def _parse_date(spec: FieldSpec, text: str, today: dt.date) -> _Outcome:
    word = text.strip().lower()
    if word == "today":
        return today.isoformat(), []
    iso = _ISO.fullmatch(text)
    if iso:
        day = _make_date(int(iso.group(4)), int(iso.group(3)), int(iso.group(1)))
        # 2026-12-05 is ISO; year-first with '/' or '.' is still unambiguous
        return day.isoformat(), []
    m = _NUMERIC_DMY.fullmatch(text)
    if m:
        return _numeric(int(m.group(1)), int(m.group(3)), m.group(4), today)
    m = _NUMERIC_DM.fullmatch(text)
    if m:
        return _numeric(int(m.group(1)), int(m.group(3)), None, today)
    for pattern, order in ((_DAY_MONTH, "dm"), (_MONTH_DAY, "md")):
        m = pattern.fullmatch(text)
        if m and m.group(2 if order == "dm" else 1).lower() in _MONTHS:
            d = int(m.group(1 if order == "dm" else 2))
            month = _MONTHS[m.group(2 if order == "dm" else 1).lower()]
            return _named(d, month, m.group(3), today)
    if _RELATIVE.search(text):
        raise _Reject(
            "relative date: give the date (the interviewer may propose one "
            "with !from suggested)"
        )
    raise _Reject(
        f"cannot read {text!r} as a date; give it as 5 December 2026 or 2026-12-05"
    )


def _year_of(digits: str | None, today: dt.date, notes: list[str]) -> int:
    if digits is None:
        notes.append(f"year assumed ({today.year})")
        return today.year
    if len(digits) == 2:
        year = _expand_year(int(digits), today)
        notes.append(f"two-digit year {digits} read as {year}")
        return year
    return int(digits)


def _named(day: int, month: int, year_digits: str | None, today: dt.date) -> _Outcome:
    notes: list[str] = []
    year = _year_of(year_digits, today, notes)
    result = _make_date(day, month, year)
    if notes:
        notes.insert(0, _read_as(result))
    return result.isoformat(), notes


def _numeric(
    first: int, second: int, year_digits: str | None, today: dt.date
) -> _Outcome:
    """``first``/``second`` in day/month order (en-SG)."""
    if second > 12:
        raise _Reject(
            f"month {second} does not exist (en-SG reads day/month); "
            "write the date in words, e.g. 5 December 2026"
        )
    notes: list[str] = []
    year = _year_of(year_digits, today, notes)
    result = _make_date(first, second, year)
    if first <= 12 and first != second:
        notes.insert(0, f"{_read_as(result)}, day/month")
    elif notes:
        notes.insert(0, _read_as(result))
    return result.isoformat(), notes


_HANDLERS = {
    FieldType.TEXT: _parse_text,
    FieldType.TEXT_BLOCK: _parse_text,
    FieldType.EMAIL: _parse_email,
    FieldType.BOOLEAN: _parse_boolean,
    FieldType.CHOICE: _parse_choice,
    FieldType.NUMBER: _parse_number,
    FieldType.MONEY: _parse_money,
    FieldType.DATE: _parse_date,
}


def resolve_default(spec: FieldSpec, *, today: dt.date) -> Any:
    """Canonical default (``today`` resolved), or None.

    An overlay default is a string; it is parsed like an answer and the
    canonical form returned (a default that needs confirming is taken as the
    author's word). A default that cannot be parsed raises ``ValueError``: the
    pack is wrong, and a guess here would print in every document."""
    default = spec.default
    if default is None:
        return None
    if spec.type is FieldType.DATE and isinstance(default, str):
        if default.strip().lower() == "today":
            return today.isoformat()
    if isinstance(default, bool):
        if spec.type is FieldType.BOOLEAN:
            return default
        raise ValueError(f"default {default!r} is not valid for a {spec.type.value}")
    if isinstance(default, (int, float, Decimal)):
        default = str(default) if not isinstance(default, float) else repr(default)
    if isinstance(default, dt.date):
        default = default.isoformat()
    if isinstance(default, dict) and spec.type is FieldType.MONEY:
        default = f"{default['currency']} {default['amount']}"
    if not isinstance(default, str):
        raise ValueError(f"default {default!r} is not valid for a {spec.type.value}")
    result = parse_value(spec, default, today=today)
    if result.status == "rejected":
        raise ValueError(
            f"default {default!r} for {spec.name!r} cannot be read as a "
            f"{spec.type.value}: {result.reason}"
        )
    return result.value
