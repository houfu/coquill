"""Engine responses. FROZEN (DESIGN.md §10.2-10.4).

Every command returns one :class:`Response`. ``protocol.text.format_text``
renders it in the budgeted text grammar; ``protocol.jsonfmt.format_json``
renders ``to_jsonable(response)`` under the ``coquill.response/1`` envelope
(ENG-13). Commands never print; ``cli.main`` prints the formatted response.

Text-mode line order is fixed by the table in DESIGN.md §10.2, not by the
field order here. Empty lists and None are omitted in text mode and kept (as
``[]``/``null``) in JSON mode. Failed overlay rules (RUL001/RUL002) travel in
``findings`` and print as ``rules:`` lines; other findings print as
``warning:``/``note:``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from coquill_engine.schema.common import Mode
from coquill_engine.schema.lint import Finding


class State(str, Enum):
    """The closed set of ``state:`` values (DESIGN.md §10.2).

    Job states: collecting, review, done, cancelled. Authoring: authoring.
    Jobless commands (find, status list, doctor, lint, purge, migrate, notice,
    test): info. Any failure: error.
    """

    COLLECTING = "collecting"
    REVIEW = "review"
    DONE = "done"
    CANCELLED = "cancelled"
    AUTHORING = "authoring"
    INFO = "info"
    ERROR = "error"


@dataclass
class LineResult:
    """Outcome of one input line. ``status``: accepted | confirm | rejected.

    ``display`` is the value as it will print (only shown in text mode when it
    differs from ``entered``). ``suggestions`` are nearest valid field names or
    choice keys for a rejection.
    """

    lineno: int
    path: str
    status: str
    display: str | None = None
    entered: str | None = None
    reason: str | None = None
    suggestions: list[str] = field(default_factory=list)


@dataclass
class Change:
    path: str
    before: str | None
    after: str | None


@dataclass
class GateChange:
    """``kind``: opened | closed | invalidated. ``because`` e.g. ``seat = icc``.
    Closed fields keep their values in the job (excluded from the document)."""

    kind: str
    fields: list[str]
    because: str


@dataclass
class IndexEntry:
    """One field in the one-line field index.

    ``type``: short code (`` `` text, ``blk``, ``num``, ``money``, ``date``,
    ``bool``, ``choice``, ``email``, ``list``). ``mark``: missing | filled |
    pending | confirm | skipped | optional. ``items``: count for lists.
    ``item_fields``: for a list, its item field names, each with ``*`` when
    required (``["amount*", "due_date*", "note"]``), so a whole item can be
    recorded from one message (GEN-2). Printed ``name:list[n]{amount*,...}``.
    """

    name: str
    type: str
    required: bool
    mark: str
    items: int | None = None
    item_fields: list[str] = field(default_factory=list)


@dataclass
class FieldIndex:
    """Every reachable field. ``collapsed_filled`` > 0 when the budget forced
    filled entries to be summarised as a count (DESIGN.md §10.5)."""

    entries: list[IndexEntry] = field(default_factory=list)
    collapsed_filled: int = 0
    #: ``status <job> --fields N``: this is page ``page`` of ``pages`` of the
    #: whole index (``protocol.text.index_pages``); 1/1 elsewhere.
    page: int = 1
    pages: int = 1


@dataclass
class HiddenField:
    name: str
    gate: str  # canonical expression source


@dataclass
class Ask:
    """A question the author would put next. ``help`` is truncated to the
    budget; ``default`` is the display form, never a relative word alone."""

    field: str
    question: str
    type: str
    optional: bool = False
    default: str | None = None
    help: str | None = None
    choices: list[str] = field(default_factory=list)


@dataclass
class CardOption:
    label: str
    value: str
    description: str | None = None


@dataclass
class Card:
    """A closed question suited to a host question card (rule 4).
    ``kind``: choice | yesno | add_another | confirm."""

    kind: str
    question: str
    header: str
    options: list[CardOption] = field(default_factory=list)
    field: str | None = None
    multi: bool = False


@dataclass
class Handoff:
    """Code could not do an optional step. ``step``: pdf. ``path``: input file
    the host skill should use."""

    step: str
    reason: str
    path: str | None = None


@dataclass
class Progress:
    required_filled: int
    required_total: int
    pending: int = 0
    confirm: int = 0


@dataclass
class ReviewRow:
    """``source``: you | from <file> | default | suggested by Claude | from job
    <id> | supplied by <tool> | answers file. ``flag``: '' | confirm | pending |
    changed | skipped."""

    field: str
    label: str
    value: str
    source: str
    flag: str = ""


@dataclass
class ReviewTable:
    rows: list[ReviewRow] = field(default_factory=list)
    page: int = 1
    pages: int = 1
    changed_only: bool = False  # a correction after review re-shows changed rows


@dataclass
class Gap:
    """Why ``finish`` cannot render. ``reason``: missing | pending | confirm |
    min_items | rule | ack | pending_gate."""

    field: str
    reason: str
    detail: str | None = None


@dataclass
class OutputInfo:
    kind: str
    path: str
    draft: bool = False


@dataclass
class CheckResult:
    """``status``: ok | warn | fail | skip."""

    name: str
    status: str
    detail: str | None = None


@dataclass
class ErrorInfo:
    code: str
    message: str
    hint: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Footer:
    """``next: !turn <n> · end the body with !end · terminator <T>``."""

    next_turn: int | None = None
    terminator: str | None = None


# --- command payloads -------------------------------------------------------


@dataclass
class FindCandidate:
    pack: str
    display_name: str
    score: float
    status: str
    reason: str


@dataclass
class FindFile:
    """A file in the project root that is no pack but can be used as it is
    (DESIGN.md §27). ``kind``: ``template`` (it holds tags: ``start`` it) or
    ``document`` (a Word file without tags: ``adapt`` it)."""

    name: str
    kind: str


@dataclass
class FindResult:
    """``match``: exact | probable | weak | none. ``confirm`` True unless exact.
    ``files``: loose files in the project root, listed whatever the match."""

    match: str
    confirm: bool
    candidates: list[FindCandidate] = field(default_factory=list)
    files: list[FindFile] = field(default_factory=list)


@dataclass
class AdaptReport:
    """Payload of ``adapt`` (DESIGN.md §27). ``template`` is the path to give
    ``start``; ``changes`` say, one line each, what differs from ``source``."""

    source: str
    template: str
    fields: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)


@dataclass
class JobSummary:
    job: str
    pack: str
    status: str
    progress: str
    last_activity: str
    stale: bool = False


@dataclass
class WorkspaceSummary:
    workspace: str
    stage: str
    last_activity: str
    stale: bool = False


@dataclass
class DamagedFile:
    """A job or workspace file ``status`` could not read (never hidden)."""

    path: str
    reason: str


@dataclass
class StatusList:
    """``status`` with no job. The formatter lists each family newest first
    (``last_activity`` descending), capped with ``+N more`` in text mode."""

    jobs: list[JobSummary] = field(default_factory=list)
    workspaces: list[WorkspaceSummary] = field(default_factory=list)
    damaged: list[DamagedFile] = field(default_factory=list)


@dataclass
class ResumeCard:
    """``status <job>``: at most 400 tokens (DESIGN.md §10.5). The field index
    and progress travel in the Response itself; this carries the rest."""

    template: str
    template_status: str
    unconfirmed: list[str] = field(default_factory=list)
    last_events: list[str] = field(default_factory=list)  # 3, one line each
    reminder: list[str] = field(default_factory=list)  # the 2-line protocol reminder


@dataclass
class ExplainResult:
    field: str
    label: str
    help: str | None
    clause: str | None  # paragraph text with the tag shown as [label]
    shown_when: str | None  # plain-words rendering of ``when``
    choices: list[str] = field(default_factory=list)


@dataclass
class DoctorReport:
    """``folder``: connected | scratch. ``can_read_word``/``can_render``
    decide the exit code (DEPENDENCY when False)."""

    checks: list[CheckResult] = field(default_factory=list)
    folder: str = "scratch"
    root: str | None = None
    can_read_word: bool = False
    can_render: bool = False
    can_pdf: bool = False


@dataclass
class BatchSummary:
    rows: int
    rendered: int
    incomplete: int
    failed: int
    jobs: list[str] = field(default_factory=list)


@dataclass
class Response:
    """The single response shape. ``exit_code`` is what the process exits with.

    ``payload`` holds one of the payload classes above, a
    ``schema.lint.LintReport``, or an authoring payload from
    ``schema.authoring`` (``StageReport``). Its type is fixed per command
    (DESIGN.md §10.4).
    """

    state: State
    mode: Mode
    command: str
    exit_code: int = 0
    job: str | None = None
    workspace: str | None = None
    replayed: bool = False
    lines: list[LineResult] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    gates: list[GateChange] = field(default_factory=list)
    index: FieldIndex | None = None
    hidden: list[HiddenField] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    handoffs: list[Handoff] = field(default_factory=list)
    progress: Progress | None = None
    review: ReviewTable | None = None
    gaps: list[Gap] = field(default_factory=list)
    outputs: list[OutputInfo] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    notice: str | None = None  # first-run confidentiality notice text (GEN-9/16)
    deliver: str | None = None  # scratch folder: the job file to hand to the user
    payload: Any = None
    error: ErrorInfo | None = None
    footer: Footer | None = None
