"""The ``set`` input grammar: transports, decoding, parsing (DESIGN.md §10.1).
Owner: WP-F (set grammar & apply). Stdlib only.
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from coquill_engine.errors import not_implemented
from coquill_engine.schema.setinput import SetBody

MAX_BODY_BYTES = 2_000_000
HEREDOC_ADVICE_BYTES = 8_000  # above this, responses advise --in


def read_body(
    stdin: BinaryIO, in_file: Path | None, *, inbox: Path | None
) -> tuple[bytes, str]:
    """Return (raw bytes, transport). ``--in`` wins over stdin. A file inside
    ``inbox`` is deleted after a successful parse (by the caller, via
    :func:`consume_inbox_file`); files elsewhere are never deleted. stdin that
    is a TTY reads as empty."""
    raise not_implemented("read_body")


def decode(raw: bytes) -> str:
    """Strict UTF-8 (BOM stripped; CRLF/CR -> LF). EncodingRefused on invalid
    UTF-8, NUL or U+FFFD. BodyTooLarge above MAX_BODY_BYTES."""
    raise not_implemented("decode")


def parse_body(
    text: str, *, require_turn: bool, default_source: str = "user"
) -> SetBody:
    """Parse the grammar. Body-level errors (TruncatedInput, GrammarError) refuse
    everything; per-line problems become SetLine(kind="invalid") entries that
    ``apply`` reports as rejected lines."""
    raise not_implemented("parse_body")


def consume_inbox_file(path: Path, inbox: Path | None) -> None:
    raise not_implemented("consume_inbox_file")


def terminator_for(job_uid: str) -> str:
    """``COQUILL_END_`` + first 4 chars of base32(job_uid bytes)."""
    raise not_implemented("terminator_for")
