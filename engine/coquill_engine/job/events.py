"""Event log helpers. Owner: WP-E. Stdlib only. Event kinds: DESIGN.md §9.4."""

from __future__ import annotations

from typing import Any

from coquill_engine.schema._base import to_jsonable
from coquill_engine.schema.job import Event, JobFile

EVENT_KINDS = frozenset(
    {
        "job_created",
        "imported_from_job",
        "notice_ack",
        "turn",
        "value_set",
        "value_changed",
        "value_cleared",
        "value_confirmed",
        "pending",
        "skipped",
        "line_rejected",
        "item_added",
        "item_removed",
        "gate_opened",
        "gate_closed",
        "invalidated",
        "rule_ack",
        "undo",
        "cancel",
        "reopen",
        "status_warning",
        "render",
        "render_failed",
        "signoff",
        "resumed",
    }
)


def append(
    job: JobFile, kind: str, *, at: str, turn: int | None = None, **data: Any
) -> Event:
    """Append with ``seq = last + 1``. ValueError for an unknown kind.

    ``data`` is stored as plain JSON (``to_jsonable``), so a ``ValueEntry`` or
    an enum passed in reads back from disk exactly as it is held in memory,
    which the append-only check in ``store.save`` relies on."""
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown event kind {kind!r}")
    seq = job.events[-1].seq + 1 if job.events else 1
    event = Event(seq=seq, at=at, kind=kind, turn=turn, data=to_jsonable(data))
    job.events.append(event)
    return event
