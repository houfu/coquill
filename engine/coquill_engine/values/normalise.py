"""Control-character normalisation by field type (ENG-3; report 13 item 2).
Owner: WP-A1. Stdlib only.

Applied to every incoming value before parsing:
* all types: Unicode NFC; strip BOM; reject NUL and U+FFFD (encoding loss);
  remove private-use U+E000/U+E001 (review-copy sentinels).
* text, email, choice, number, money, date: ``\\r\\n``/``\\r``/``\\n``/``\\x0b``
  -> one space; ``\\t`` -> space; every other C0/C1 control removed;
  leading/trailing whitespace trimmed.
* text_block: ``\\r\\n``/``\\r``/``\\x0b`` -> ``\\n``; ``\\t`` kept; other
  controls (``\\a``, ``\\f``...) removed; trailing spaces per line trimmed.

Beyond the table (same intent, same two outcomes): U+0085 NEL, U+2028 and
U+2029 are line breaks (space / ``\\n``); U+FFFE and U+FFFF (not legal in XML)
are removed; a lone surrogate is encoding loss like U+FFFD.

Rejection is an ``EncodingRefused`` exception (``Normalised`` has no field for
it); ``parse_value`` turns it into a ``rejected`` result.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from coquill_engine.schema.common import FieldType
from coquill_engine.errors import EncodingRefused

SENTINELS = ("", "")
_LINE_BREAKS = "\r\n\x0b\x85  "
_REMOVE_ALWAYS = {"﻿", "", "", "￾", "￿"}
_SUSPECT_RE = re.compile(r"(?<=[A-Za-z])\?(?=[A-Za-z])")


@dataclass
class Normalised:
    text: str
    changed: bool
    removed: list[str]  # repr() of removed characters, for the reason line
    encoding_suspect: bool  # "M?ller"-style loss; caller marks the value confirm


def _is_control(ch: str) -> bool:
    cp = ord(ch)
    return cp < 0x20 or 0x7F <= cp <= 0x9F


def normalise(text: str, ftype: FieldType) -> Normalised:
    """Normalise ``text`` for ``ftype``. Raises ``EncodingRefused`` for NUL,
    U+FFFD or a lone surrogate (the caller says "re-send via --in")."""
    original = text
    text = unicodedata.normalize("NFC", text)
    for ch in text:
        if ch == "\x00" or ch == "�" or "\ud800" <= ch <= "\udfff":
            raise EncodingRefused(
                f"encoding loss: {ch!r} in the value",
                hint="re-send via --in",
            )
    block = ftype is FieldType.TEXT_BLOCK
    removed: list[str] = []
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in _REMOVE_ALWAYS:
            removed.append(repr(ch))
        elif ch in _LINE_BREAKS:
            if ch == "\r" and text[i + 1 : i + 2] == "\n":
                i += 1  # CRLF is one break
            out.append("\n" if block else " ")
        elif ch == "\t":
            out.append("\t" if block else " ")
        elif _is_control(ch):
            removed.append(repr(ch))
        else:
            out.append(ch)
        i += 1
    result = "".join(out)
    if block:
        lines = [line.rstrip() for line in result.split("\n")]
        while lines and not lines[0]:
            lines.pop(0)
        while lines and not lines[-1]:
            lines.pop()
        result = "\n".join(lines)
    else:
        result = result.strip()
    suspect = (
        ftype in (FieldType.TEXT, FieldType.TEXT_BLOCK)
        and result.isascii()
        and bool(_SUSPECT_RE.search(result))
    )
    return Normalised(
        text=result,
        changed=result != original,
        removed=list(dict.fromkeys(removed)),
        encoding_suspect=suspect,
    )
