"""Turn idempotency for set, start, undo and authoring bodies (DESIGN.md §9.5).
Owner: WP-F. Stdlib only.

Every mutating command does, in order: lock -> ``check_turn`` (replay or
conflict) -> apply -> build the Response -> ``record_turn`` -> save.
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import TurnConflict
from coquill_engine.schema.job import JobFile, TurnRecord


def check_turn(job: JobFile, n: int, body_sha256: str) -> TurnRecord | None:
    """The stored TurnRecord when ``(n, body_sha256)`` was seen (caller
    re-emits its response with ``replayed=True``); None when ``n`` is new;
    TurnConflict when ``n`` was seen with another body.

    A turn that was undone keeps its number: the same body again is still a
    replay (nothing is re-applied), another body is a conflict."""
    rec = job.turns.get(str(n))
    if rec is None:
        return None
    if rec.body_sha256 == body_sha256:
        return rec
    nxt = next_turn(job)
    raise TurnConflict(
        f"turn {n} was already sent with a different body; nothing was applied",
        hint=f"a new user message is a new turn: use !turn {nxt}",
        details={"turn": n, "next_turn": nxt, "undone": rec.undone},
    )


def record_turn(
    job: JobFile,
    n: int,
    body_sha256: str,
    *,
    first_seq: int,
    last_seq: int,
    response: dict[str, Any],
) -> TurnRecord:
    """Store the turn's idempotency record (``response`` is
    ``to_jsonable(Response)`` as first returned)."""
    rec = TurnRecord(
        n=n,
        body_sha256=body_sha256,
        first_seq=first_seq,
        last_seq=last_seq,
        response=response,
    )
    job.turns[str(n)] = rec
    return rec


def next_turn(job: JobFile) -> int:
    """max(n) + 1 over all turns, undone included."""
    nums = [int(k) for k in job.turns if k.lstrip("-").isdigit()]
    return max(nums, default=0) + 1
