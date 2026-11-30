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

    A turn that was undone does not replay: the user is redoing it, so the
    same number is applied afresh (same body or another) and
    :func:`record_turn` replaces the undone record. ``apply.rebuild`` leaves
    out the undone application by its event range, not by turn number."""
    rec = job.turns.get(str(n))
    if rec is None or rec.undone:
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


#: Response keys that describe what the turn itself did; everything else in a
#: replayed response (index, hidden, asks, cards, progress, review, findings,
#: footer, state) must come from the job as it is now.
TURN_KEYS = ("lines", "changes", "gates", "exit_code", "notice", "handoffs")


def replay_response(stored: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """The response for a replayed turn: what the turn did, from ``stored``
    (its record), and where the job is now, from ``current`` (a response
    built from today's ``state.view`` and footer, as ``to_jsonable``), with
    ``replayed`` True. So a replay never shows a stale index, table or
    ``next: !turn``."""
    out = dict(current)
    for key in TURN_KEYS:
        if key in stored:
            out[key] = stored[key]
    out["replayed"] = True
    return out


def next_turn(job: JobFile) -> int:
    """max(n) + 1 over all turns, undone included."""
    nums = [int(k) for k in job.turns if k.lstrip("-").isdigit()]
    return max(nums, default=0) + 1
