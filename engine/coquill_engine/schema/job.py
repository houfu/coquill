"""The job file: the only state format (§5.3, ENG-5, GEN-14). FROZEN (DESIGN.md §9).

One JSON file per job, ``output/<job_id>/<job_id>.job.json``. It holds the
canonical values, what the user typed, the source of each value, every turn's
idempotency record and the append-only event log. The renderer reads this and
the compiled template, nothing else.

Value paths: scalar fields are keyed by name in ``scalars``; loop items live in
``lists[<field>]`` as :class:`ListItem` with a stable ``uid``. In the ``set``
grammar items are addressed 1-based (``milestones[1].due_date``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from coquill_engine import JOB_SCHEMA
from coquill_engine.schema.lint import Finding


class JobStatus(str, Enum):
    """Persisted status. ``error`` is a response state, never persisted."""

    COLLECTING = "collecting"
    REVIEW = "review"
    DONE = "done"
    CANCELLED = "cancelled"


class ValueState(str, Enum):
    SET = "set"  # counts as answered
    NEEDS_CONFIRM = (
        "needs_confirm"  # parsed but ambiguous, suggested, or from a tool/job
    )
    PENDING = "pending"  # "I don't know yet"; blocks finish unless --draft
    SKIPPED = "skipped"  # optional field deliberately left out ("not given")


class SourceKind(str, Enum):
    """Where a value came from. Table wording in DESIGN.md §9.3."""

    USER = "user"  # the user said it
    FILE = "file"  # read from a named document the user supplied (ref = file name)
    PARTY = "party"  # party record (Later, GEN-12; reserved)
    DEFAULT = "default"  # the author's default
    SUGGESTED = "suggested"  # inferred by the model; needs an explicit yes
    JOB = "job"  # copied by start --from-job (ref = job id); needs confirming
    TOOL = "tool"  # supplied by another plugin's skill (ref = tool name; GEN-17)
    ANSWERS = "answers"  # fill/batch answers file or CSV row (ref = file[:row])


@dataclass
class ValueSource:
    kind: SourceKind
    ref: str | None = None
    quote: str | None = None  # the user's words (required for gates, GEN-15)


@dataclass
class ValueEntry:
    """One value. ``value`` is canonical JSON (DESIGN.md §8.1); None when
    pending/skipped. ``entered`` is the as-entered text exactly as received.
    ``reason`` explains NEEDS_CONFIRM / PENDING. ``turn`` and ``seq`` point at
    the turn and event that last changed it."""

    value: Any
    entered: str | None
    source: ValueSource
    state: ValueState = ValueState.SET
    reason: str | None = None
    turn: int | None = None
    seq: int = 0


@dataclass
class ListItem:
    uid: str  # 8 hex chars, unique within the job, never reused
    fields: dict[str, ValueEntry] = field(default_factory=dict)


@dataclass
class Event:
    """Append-only log entry. ``kind`` values are listed in DESIGN.md §9.4."""

    seq: int
    at: str  # ISO 8601 UTC, second precision, "Z"
    kind: str
    turn: int | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class TurnRecord:
    """Idempotency record for one ``set`` (or ``start``) call.

    ``body_sha256`` is over the normalised body (LF line ends, BOM stripped,
    ``!turn`` line included). ``response`` is ``to_jsonable(Response)`` as first
    returned; a replay re-emits it with ``replayed=True``.
    """

    n: int
    body_sha256: str
    first_seq: int
    last_seq: int
    response: dict[str, Any]
    undone: bool = False


@dataclass
class OutputRecord:
    """A file the engine wrote into the job folder (relative path)."""

    kind: str  # docx | pdf | txt | md | review_docx | record_md | record_json
    path: str
    sha256: str
    version: int = 1
    draft: bool = False
    at: str = ""


@dataclass
class Signoff:
    by: str
    at: str
    output_sha256: str
    output_path: str


@dataclass
class RuleAck:
    """Acknowledgement of an ``escalate`` rule (ENG-2), via ``!ack <rule_id>``."""

    rule_id: str
    at: str
    turn: int | None
    quote: str | None = None


@dataclass
class NoticeAck:
    """GEN-16 first-run notice acknowledgement. ``role``: lawyer |
    supervised | self. Also kept in ``<root>/.coquill/notice.json`` when the
    project folder is connected (DESIGN.md §9.6)."""

    role: str
    at: str
    notice_version: str


@dataclass
class JobFile:
    schema: str = JOB_SCHEMA
    job_id: str = ""  # <pack>_<YYYY-MM-DD>_<NN>
    job_uid: str = ""  # 32 hex chars, random
    terminator: str = ""  # COQUILL_END_<4 base32 chars of job_uid>
    version: int = 1  # reopen increments
    pack: str = ""
    pack_dir: str = ""  # as resolved when the job started (informational)
    template_sha256: str = ""
    overlay_sha256: str | None = None
    compiled_cache_key: str = ""
    template_status: str = "draft"  # effective status at start
    review_required: bool = False
    engine_version: str = ""  # engine that created the job
    created_at: str = ""
    updated_at: str = ""
    status: JobStatus = JobStatus.COLLECTING
    unattended: bool = False  # fill / batch: never asks, cannot sign off
    start_fingerprint: str = ""  # sha256(template_sha256, body_sha256, from_job)
    from_job: str | None = None
    scalars: dict[str, ValueEntry] = field(default_factory=dict)
    lists: dict[str, list[ListItem]] = field(default_factory=dict)
    acks: list[RuleAck] = field(default_factory=list)
    turns: dict[str, TurnRecord] = field(default_factory=dict)  # key = str(n)
    events: list[Event] = field(default_factory=list)
    outputs: list[OutputRecord] = field(default_factory=list)
    signoff: Signoff | None = None
    notice: NoticeAck | None = None
    warnings: list[Finding] = field(default_factory=list)  # written into the record
