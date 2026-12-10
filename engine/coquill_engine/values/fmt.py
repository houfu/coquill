"""Pure formatting helpers shared by the display wrappers and the filters
(DESIGN.md §8.5). Owner: WP-A1. Stdlib only; imports nothing from display or
filters, so both can import it."""

from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Context, Decimal

from coquill_engine.values import locale as loc

#: Wide enough for any amount the parser accepts (<= 18 integer digits).
CTX = Context(prec=80)
CENT = Decimal("0.01")
MONEY_STYLES = ("code", "symbol", "plain", "whole")
DEFAULT_DATE_FORMAT = "d MMMM yyyy"
MAX_WORDS = 10**36

_ISO_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")


# --- numbers -----------------------------------------------------------------


def to_decimal(value: object) -> Decimal:
    """Decimal from int, Decimal, float (via repr) or a plain decimal string.
    bool is refused: ``True`` is not the number 1."""
    if isinstance(value, bool):
        raise TypeError("a boolean is not a number")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        result = Decimal(repr(value))
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip())
        except Exception:
            raise ValueError(f"not a number: {value!r}") from None
    else:
        raise TypeError(f"not a number: {type(value).__name__}")
    if not result.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return result


def quantize_cents(amount: Decimal) -> Decimal:
    """Two decimal places, half-up (never banker's rounding); no negative zero."""
    q = amount.quantize(CENT, rounding=ROUND_HALF_UP, context=CTX)
    return q + 0 if q == 0 else q  # Decimal('-0.00') -> Decimal('0.00')


def group_digits(digits: str) -> str:
    """``'48000'`` -> ``'48,000'`` (digits only, no sign)."""
    out = []
    while len(digits) > 3:
        out.append(digits[-3:])
        digits = digits[:-3]
    out.append(digits)
    return ",".join(reversed(out))


def _grouped(amount: Decimal, places: int | None) -> str:
    """Sign, grouped integer part and the fraction of ``amount``; ``places``
    None keeps the fraction as it is."""
    if places is not None:
        amount = amount.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP, CTX)
    text = format(amount, "f")
    sign = ""
    if text.startswith("-"):
        sign, text = "-", text[1:]
    whole, _, frac = text.partition(".")
    if sign and amount == 0:
        sign = ""
    return sign + group_digits(whole) + ("." + frac if frac else "")


def format_number(value: Decimal, fmt: str | None = None) -> str:
    """Plain with thousands separators (``48,000``, ``12.5``) or a simple
    pattern: ``#,##0.00`` (``,`` groups, ``0`` required digit, ``#`` optional)."""
    if fmt is None:
        return _grouped(value, None)
    m = re.fullmatch(r"([#0,]+)(?:\.([0#]*))?", fmt)
    if not m:
        raise ValueError(f"unsupported number format {fmt!r}; use e.g. '#,##0.00'")
    int_part, frac_part = m.group(1), m.group(2) or ""
    places = len(frac_part)
    text = _grouped(value, places)
    if "." in text:
        whole, _, frac = text.partition(".")
        required = frac_part.count("0")
        frac = frac.rstrip("0")
        frac = frac + "0" * (required - len(frac)) if len(frac) < required else frac
        text = whole + ("." + frac if frac else "")
    if "," not in int_part:
        text = text.replace(",", "")
    min_int = int_part.replace(",", "").count("0")
    sign = "-" if text.startswith("-") else ""
    body = text.lstrip("-")
    whole, dot, frac = body.partition(".")
    plain_whole = whole.replace(",", "")
    if len(plain_whole) < min_int:
        plain_whole = plain_whole.zfill(min_int)
        whole = group_digits(plain_whole) if "," in int_part else plain_whole
    return sign + whole + dot + frac


def format_money(amount: Decimal, currency: str | None, style: str = "code") -> str:
    """``code`` ``SGD 48,000.00`` | ``symbol`` ``S$48,000.00`` | ``plain``
    ``48,000.00`` | ``whole`` ``48,000``. A negative amount puts ``-`` first.
    ``whole`` refuses an amount with cents rather than rounding it silently."""
    if style not in MONEY_STYLES:
        raise ValueError(
            f"unknown money style {style!r}; use one of {', '.join(MONEY_STYLES)}"
        )
    amount = quantize_cents(amount)
    if style == "whole":
        if amount != amount.to_integral_value():
            raise ValueError(
                f"money style 'whole' needs a whole amount, got {amount}; use 'plain'"
            )
        return _grouped(amount, 0)
    number = _grouped(amount, 2)
    sign = "-" if number.startswith("-") else ""
    number = number.lstrip("-")
    if style == "plain":
        return sign + number
    if not currency:
        raise ValueError(f"money style {style!r} needs a currency")
    if style == "code":
        return f"{sign}{currency} {number}"
    symbol = loc.CODE_SYMBOLS.get(currency)
    return f"{sign}{symbol}{number}" if symbol else f"{sign}{currency} {number}"


# --- dates -------------------------------------------------------------------


def parse_iso_date(text: str) -> dt.date:
    """Strict ``YYYY-MM-DD``; ValueError otherwise."""
    m = _ISO_RE.fullmatch(text.strip())
    if not m:
        raise ValueError(f"not an ISO date (YYYY-MM-DD): {text!r}")
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


_DATE_RUNS = {"d": (1, 2), "M": (1, 2, 3, 4), "y": (2, 4), "E": (4,)}


def format_date(day: dt.date, pattern: str = DEFAULT_DATE_FORMAT) -> str:
    """LDML subset: d dd M MM MMM MMMM yy yyyy EEEE, literal text in single
    quotes (``''`` is a quote). Any other unquoted ASCII letter is an error."""
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "'":
            if pattern[i + 1 : i + 2] == "'":
                out.append("'")
                i += 2
                continue
            i += 1
            while True:
                if i >= n:
                    raise ValueError(f"unterminated quote in date format {pattern!r}")
                if pattern[i] == "'":
                    if pattern[i + 1 : i + 2] == "'":
                        out.append("'")
                        i += 2
                        continue
                    i += 1
                    break
                out.append(pattern[i])
                i += 1
        elif ch.isascii() and ch.isalpha():
            j = i
            while j < n and pattern[j] == ch:
                j += 1
            run = j - i
            if run not in _DATE_RUNS.get(ch, ()):
                raise ValueError(
                    f"unsupported date format letters {ch * run!r} in {pattern!r}"
                    " (use d dd M MM MMM MMMM yy yyyy EEEE; quote literal text)"
                )
            out.append(_date_token(day, ch, run))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _date_token(day: dt.date, letter: str, run: int) -> str:
    if letter == "d":
        return str(day.day).zfill(run)
    if letter == "M":
        if run <= 2:
            return str(day.month).zfill(run)
        name = loc.MONTH_NAMES[day.month - 1]
        return name[:3] if run == 3 else name
    if letter == "y":
        return f"{day.year:04d}" if run == 4 else f"{day.year % 100:02d}"
    return loc.WEEKDAY_NAMES[day.weekday()]


# --- words -------------------------------------------------------------------

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = (
    "",
    "thousand",
    "million",
    "billion",
    "trillion",
    "quadrillion",
    "quintillion",
    "sextillion",
    "septillion",
    "octillion",
    "nonillion",
    "decillion",
)


def _below_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + ("-" + _ONES[ones] if ones else "")


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    if not hundreds:
        return _below_100(rest)
    text = _ONES[hundreds] + " hundred"
    return text + (" and " + _below_100(rest) if rest else "")


def cardinal(n: int) -> str:
    """British English: ``one hundred and five``, ``one thousand and one``,
    hyphenated tens, no commas, ``minus`` for negatives."""
    if abs(n) >= MAX_WORDS:
        raise ValueError("number too large to write in words")
    if n < 0:
        return "minus " + cardinal(-n)
    if n == 0:
        return "zero"
    groups = []
    while n:
        n, g = divmod(n, 1000)
        groups.append(g)
    pieces = []
    for idx in range(len(groups) - 1, -1, -1):
        g = groups[idx]
        if not g:
            continue
        words = _below_1000(g)
        if idx:
            words += " " + _SCALES[idx]
        elif g < 100 and pieces:
            words = "and " + words
        pieces.append(words)
    return " ".join(pieces)


def decimal_words(value: Decimal) -> str:
    """``12.05`` -> ``twelve point zero five``; the digits are read as written."""
    text = format(value, "f")
    sign, text = ("minus ", text[1:]) if text.startswith("-") else ("", text)
    whole, _, frac = text.partition(".")
    out = cardinal(int(whole))
    if frac:
        out += " point " + " ".join(_ONES[int(d)] for d in frac)
    return sign + out


def money_words(amount: Decimal, currency: str) -> str:
    """``forty-eight thousand Singapore dollars and fifty cents``."""
    amount = quantize_cents(amount)
    negative = amount < 0
    amount = abs(amount)
    whole = int(amount)
    cents = int((amount - whole) * 100)
    major = loc.CURRENCY_NAMES.get(currency, (currency, currency))
    minor = loc.CURRENCY_MINOR_NAMES.get(currency, loc.DEFAULT_MINOR_NAMES)
    text = f"{cardinal(whole)} {major[0] if whole == 1 else major[1]}"
    if cents:
        text += f" and {cardinal(cents)} {minor[0] if cents == 1 else minor[1]}"
    return ("minus " if negative else "") + text


_ORD_IRREGULAR = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}


def ordinal_suffix(n: int) -> str:
    """``1st 2nd 3rd 4th``, with 11th 12th 13th 111th 112th 113th."""
    if n % 100 in (11, 12, 13):
        return f"{n}th"
    ending = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{ending}"


def ordinal_words(n: int) -> str:
    """``first``, ``twenty-first``, ``one hundred and first``, ``hundredth``."""
    text = cardinal(n)
    head, sep, last = text.rpartition(" ")
    head2, hy, last2 = last.rpartition("-")
    word = last2
    if word in _ORD_IRREGULAR:
        word = _ORD_IRREGULAR[word]
    elif word.endswith("y"):
        word = word[:-1] + "ieth"
    else:
        word += "th"
    return head + sep + head2 + hy + word
