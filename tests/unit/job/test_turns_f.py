"""Turn idempotency (DESIGN.md §9.5, ENG-19)."""

from __future__ import annotations

import pytest

from coquill_engine.errors import TurnConflict
from coquill_engine.job import turns
from coquill_engine.schema.job import JobFile


@pytest.mark.req("ENG-19")
def test_new_replay_and_conflict():
    job = JobFile(job_id="nda_2026-12-01_01")
    assert turns.next_turn(job) == 1
    assert turns.check_turn(job, 1, "a" * 64) is None
    rec = turns.record_turn(
        job, 1, "a" * 64, first_seq=2, last_seq=5, response={"state": "collecting"}
    )
    assert job.turns["1"] is rec
    assert turns.check_turn(job, 1, "a" * 64) is rec
    with pytest.raises(TurnConflict) as exc:
        turns.check_turn(job, 1, "b" * 64)
    assert "!turn 2" in exc.value.hint
    assert exc.value.details["next_turn"] == 2


@pytest.mark.req("ENG-19")
def test_next_turn_counts_gaps_and_undone_turns():
    job = JobFile()
    turns.record_turn(job, 3, "a", first_seq=1, last_seq=1, response={})
    rec = turns.record_turn(job, 7, "b", first_seq=2, last_seq=2, response={})
    rec.undone = True
    assert turns.next_turn(job) == 8
    # an undone turn keeps its number: same body is a replay, another conflicts
    assert turns.check_turn(job, 7, "b") is rec
    with pytest.raises(TurnConflict):
        turns.check_turn(job, 7, "c")
