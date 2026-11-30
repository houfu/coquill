"""Apply a parsed body to a job (ENG-19, GEN-2, GEN-4, GEN-15). Owner: WP-F.

Each line is applied on its own, in order; a rejected line changes nothing.
The whole call is one turn: events for its lines share ``turn``; state is
saved once (by the command). Rules enforced here:
* unknown field -> rejected with up to 3 nearest names (difflib), never created;
* a field not currently reachable -> rejected ("hidden until <gate>"), except
  that a body may set the gate and its dependants in one call (lines are
  applied in order, so put the gate first; a dependant before its gate is
  retried once after all other lines);
* gate or choice set with ``!from user`` requires a ``!quote`` for that path,
  else rejected ("gate needs the user's words"); ``!from suggested`` on a gate
  or choice is rejected unless the field has an author default (GEN-15);
* suggested/tool/job sources -> NEEDS_CONFIRM; ``!confirm`` or a re-send
  ``!from user`` promotes to SET;
* ``!skip`` only on optional fields; ``!pending`` on any field.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile
from coquill_engine.schema.response import Change, GateChange, LineResult
from coquill_engine.schema.setinput import SetBody


@dataclass
class ApplyOutcome:
    lines: list[LineResult] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    gates: list[GateChange] = field(default_factory=list)
    first_seq: int = 0
    last_seq: int = 0

    @property
    def rejected(self) -> int:
        return sum(1 for r in self.lines if r.status == "rejected")


def apply_body(
    job: JobFile, compiled: CompiledTemplate, body: SetBody, *, now: str, today: str
) -> ApplyOutcome:
    raise not_implemented("apply_body")


def undo_last_turn(
    job: JobFile, compiled: CompiledTemplate, *, turn: int | None, now: str
) -> ApplyOutcome:
    """``turn`` given: undo exactly that turn if it is the latest non-undone
    turn; if it is already undone, return an empty outcome (idempotent repeat);
    otherwise StateConflict. ``turn`` None: the latest. Mark the turn undone and recompute values by
    replaying all events except undone turns' (DESIGN.md §9.5). Appends an
    ``undo`` event. StateConflict when there is nothing to undo."""
    raise not_implemented("undo_last_turn")


def copy_from_job(
    job: JobFile, source: JobFile, compiled: CompiledTemplate, *, now: str
) -> ApplyOutcome:
    """``start --from-job``: matching names and compatible types, source
    ``job:<id>``, state NEEDS_CONFIRM."""
    raise not_implemented("copy_from_job")
