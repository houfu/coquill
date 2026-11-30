"""Control-character normalisation by field type (ENG-3; report 13 item 2).
Owner: WP-A1. Stdlib only.

Applied to every incoming value before parsing:
* all types: Unicode NFC; strip BOM; reject NUL and U+FFFD (encoding loss);
  remove private-use U+E000/U+E001 (review-copy sentinels).
* text, email, choice, number, money, date: ``\r\n``/``\r``/``\n``/``\x0b``
  -> one space; ``\t`` -> space; every other C0/C1 control removed;
  leading/trailing whitespace trimmed.
* text_block: ``\r\n``/``\r``/``\x0b`` -> ``\n``; ``\t`` kept; other
  controls (``\a``, ``\f``...) removed; trailing spaces per line trimmed.
"""

from __future__ import annotations

from dataclasses import dataclass

from coquill_engine.schema.common import FieldType
from coquill_engine.errors import not_implemented


@dataclass
class Normalised:
    text: str
    changed: bool
    removed: list[str]  # repr() of removed characters, for the reason line
    encoding_suspect: bool  # "M?ller"-style loss; caller marks the value confirm


def normalise(text: str, ftype: FieldType) -> Normalised:
    raise not_implemented("normalise")
