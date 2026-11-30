"""Turn idempotency for set, start, undo and authoring bodies (DESIGN.md §9.5).
Owner: WP-F. Stdlib only.

Every mutating command does, in order: lock -> ``check_turn`` (replay or
conflict) -> apply -> build the Response -> ``record_turn`` -> save.
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import not_implemented
from coquill_engine.schema.job import JobFile, TurnRecord


def check_turn(job: JobFile, n: int, body_sha256: str) -> TurnRecord | None:
    """The stored TurnRecord when ``(n, body_sha256)`` was seen (caller
    re-emits its response with ``replayed=True``); None when ``n`` is new;
    TurnConflict when ``n`` was seen with another body."""
    raise not_implemented("check_turn")


def record_turn(
    job: JobFile,
    n: int,
    body_sha256: str,
    *,
    first_seq: int,
    last_seq: int,
    response: dict[str, Any],
) -> TurnRecord:
    raise not_implemented("record_turn")


def next_turn(job: JobFile) -> int:
    """max(n) + 1 over all turns, undone included."""
    raise not_implemented("next_turn")
