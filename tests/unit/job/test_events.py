"""events: the append-only log (ENG-5)."""

from __future__ import annotations

import pytest

from coquill_engine.job import events
from coquill_engine.schema._base import dumps, loads
from coquill_engine.schema.job import (
    JobFile,
    SourceKind,
    ValueEntry,
    ValueSource,
    ValueState,
)


@pytest.mark.req("ENG-5")
def test_append_numbers_from_one_and_rejects_unknown_kinds():
    job = JobFile(job_id="nda_2026-12-01_01")
    first = events.append(job, "job_created", at="2026-12-01T00:00:00Z", pack="NDA")
    second = events.append(job, "turn", at="2026-12-01T00:00:01Z", turn=1, n=1)
    assert (first.seq, second.seq) == (1, 2)
    assert second.turn == 1 and second.data == {"n": 1}
    with pytest.raises(ValueError):
        events.append(job, "value_teleported", at="2026-12-01T00:00:02Z")
    assert len(job.events) == 2
    assert "resumed" in events.EVENT_KINDS and len(events.EVENT_KINDS) == 25


@pytest.mark.req("ENG-5")
def test_value_events_round_trip_through_the_file_unchanged():
    """The append-only check compares memory with disk, so an event must read
    back exactly as it is held (enums, nested entries, non-Latin text)."""
    job = JobFile(job_id="nda_2026-12-01_01")
    entry = ValueEntry(
        value="新加坡 Pte. Ltd. & Co",
        entered=" 新加坡 Pte. Ltd. & Co ",
        source=ValueSource(SourceKind.FILE, ref="letter.pdf", quote="“yes”"),
        state=ValueState.NEEDS_CONFIRM,
        turn=3,
        seq=4,
    )
    events.append(
        job, "value_set", at="2026-12-01T00:00:00Z", turn=3, path="party", entry=entry
    )
    held = job.events[0]
    assert held.data["entry"]["source"]["kind"] == "file"
    assert held.data["entry"]["state"] == "needs_confirm"
    back = loads(JobFile, dumps(job))
    assert back.events == job.events
