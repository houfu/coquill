"""Event log helpers. Owner: WP-E. Stdlib only. Event kinds: DESIGN.md §9.4."""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import not_implemented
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
    """Append with ``seq = last + 1``. ValueError for an unknown kind."""
    raise not_implemented("events.append")
