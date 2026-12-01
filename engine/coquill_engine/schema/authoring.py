"""Authoring workspace files (S0-S7). FROZEN (DESIGN.md §12).

Workspace layout (``authoring/<pack>/``)::

    workspace.json          Workspace: stages, sources, provenance, event log
    sources/<source_id>.docx  immutable copies (AUT-9); never written after S0
    census.json             CensusReport per source (S0)
    extract/<source_id>.json  ParagraphModel (S1)
    candidates.json         CandidateSet (S2, code)
    proposal.json           ProposalTable (S2 model rows + S3 decisions)
    proposal.md             generated, human-readable; never read back
    plan.json               TagPlan (written when Gate 1 passes)
    build/template.docx     tagged copy (S4); build/redline.docx (AUT-13)
    build/invariant.json    InvariantReport (S4)
    overlay.draft.yaml      S5 draft; build/lint.json
    prove/answers/<id>.yaml, prove/renders/, prove/roundtrip.json (S6)
    freeze.json             FreezeRecord (S7)

The workspace identifier is ``author/<pack>`` (never a job id).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine import WORKSPACE_SCHEMA
from coquill_engine.schema.common import FieldType, Severity, SourceLocation
from coquill_engine.schema.job import Event

STAGES = ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7")

#: Proposal row classes (§5.4 S2). ``artefact`` = form scaffolding to remove
#: (brackets, "[insert ...]", "delete as appropriate", drafting notes).
ROW_CLASSES = ("variable", "option", "one_off", "artefact", "unknown")

#: Mandatory Gate 1 questions (§5.4 "Gate 1 in practice"; report 14 item 4).
GATE1_QUESTIONS = {
    "Q1": "Is this difference a designed option, or was it negotiated out?",
    "Q2": "When absent, what replaces it: nothing, or wording you supply?",
    "Q3": "Is this value linked to another (the same answer in several places)?",
    "Q4": "Where does the slot start and end (article, plural, punctuation, spaces)?",
    "Q5": "Replace every occurrence, or only at the definition?",
    "Q6": "Always asked, defaulted (by whom), or constant for the firm?",
    "Q7": "Closed list or free text? If a list, whose labels?",
    "Q8": "Where does the answer come from: deal fact, party record, firm constant?",
}


@dataclass
class StageState:
    """``status``: pending | done | stale (an earlier stage was re-run) | blocked."""

    stage: str
    status: str = "pending"
    at: str | None = None
    inputs_sha256: str | None = None  # hash of the files the stage read
    note: str | None = None


@dataclass
class ReuseConfirmation:
    """AUT-16: the author's confirmation that the source may be reused.
    ``basis``: own_form | firm_form | engagement_terms | consent | public_licence."""

    by: str
    at: str
    basis: str
    quote: str | None = None


@dataclass
class SourceRecord:
    """One source document. ``role``: base | other."""

    source_id: str  # src1, src2, ...
    original_name: str
    sha256: str
    size: int
    copied_at: str
    role: str = "other"
    origin: str = ""  # where it came from, in the author's words
    licence: str | None = None
    attribution: str | None = None
    share_scope: str = "private"  # private | firm | public
    reuse: ReuseConfirmation | None = None
    refused: bool = False  # census found a refuse-disposition construct
    #: precedent (executed) | form (blank) | example (a completed example of
    #: the one form among the sources); DESIGN.md §12.6a. Additive, defaulted.
    kind: str = "precedent"


@dataclass
class Workspace:
    schema: str = WORKSPACE_SCHEMA
    workspace: str = ""  # author/<pack>
    pack: str = ""
    entry: str = "S0"  # S0 for intake; S5 for adopt
    created_at: str = ""
    updated_at: str = ""
    engine_version: str = ""
    sources: list[SourceRecord] = field(default_factory=list)
    stages: dict[str, StageState] = field(default_factory=dict)
    turns: dict[str, dict[str, Any]] = field(default_factory=dict)  # same rule as jobs
    events: list[Event] = field(default_factory=list)


# --- S0 census ---------------------------------------------------------------


@dataclass
class CensusItem:
    """One construct found. ``disposition``: refuse | warn | handle | note
    (report 13 §5 table). ``construct`` names are listed in DESIGN.md §12.2."""

    construct: str
    disposition: str
    count: int
    locations: list[SourceLocation] = field(default_factory=list)
    detail: str | None = None


@dataclass
class CensusReport:
    source_id: str
    format: str  # docx | dotx | docm | doc | rtf | encrypted | other
    items: list[CensusItem] = field(default_factory=list)
    dirtiness: dict[str, float] = field(default_factory=dict)  # report 15 A9 metrics

    @property
    def refused(self) -> bool:
        return any(i.disposition == "refuse" for i in self.items)


# --- S1 extract --------------------------------------------------------------


@dataclass
class RunSpan:
    """Merged run: ``[start, end)`` in paragraph text with one formatting
    signature (spike 2 ``run_signature``; rsids and proofErr ignored)."""

    start: int
    end: int
    fmt: str


@dataclass
class Signal:
    """Something in the source that suggests variability.

    ``kind``: bracket | highlight | comment | defined_term | xref_field |
    words_figures | execution_block | drafting_note | underscore_blank |
    merge_field | footnote.
    ``shape`` (brackets only): blank | default | alternatives | optional |
    drafting_note | unknown | excluded (citation/editorial).
    """

    kind: str
    span: list[int]
    text: str
    shape: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Paragraph:
    """Paragraph with a stable id ``<source_id>/<story>/<index:04d>``.

    ``text`` is the *base view*: tracked insertions rejected (sources with
    tracked changes are refused at S0 anyway). ``barriers`` are spans tagging
    must not cross: field results, bookmark/comment ranges, content controls.
    """

    id: str
    location: SourceLocation
    text: str
    style: str | None = None
    numbering: dict[str, Any] | None = None  # {num_id, ilvl, label}
    runs: list[RunSpan] = field(default_factory=list)
    barriers: list[dict[str, Any]] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    in_textbox: bool = False
    hidden_spans: list[list[int]] = field(default_factory=list)


@dataclass
class ParagraphModel:
    source_id: str
    source_sha256: str
    paragraphs: list[Paragraph] = field(default_factory=list)
    defined_terms: dict[str, str] = field(default_factory=dict)  # term -> paragraph id


# --- S2 candidates and proposal ---------------------------------------------


@dataclass
class Evidence:
    source_id: str
    paragraph_id: str
    text: str
    signal: str | None = None


@dataclass
class Candidate:
    """Code-found span (S2). ``basis``: signal | diff | presence | repeat."""

    id: str  # C001...
    paragraph_id: str
    span: list[int]
    text: str
    basis: str
    evidence: list[Evidence] = field(default_factory=list)
    single_source: bool = True


@dataclass
class CandidateSet:
    sources: list[str]
    candidates: list[Candidate] = field(default_factory=list)
    alignment: list[dict[str, Any]] = field(default_factory=list)  # AUT-11 pairs


@dataclass
class Decision:
    """Author decision at Gate 1. ``action``: accept | reject | rename.
    ``wording_origin`` for any added wording: author | model_accepted."""

    action: str
    by: str
    at: str
    name: str | None = None
    klass: str | None = None
    wording: dict[str, str] = field(default_factory=dict)  # branch -> text
    wording_origin: str | None = None
    answers: dict[str, str] = field(default_factory=dict)  # Q1..Q8 -> answer


@dataclass
class ProposalRow:
    """Fixed columns (§5.4; report 14 item 3). Defaults to ``unknown``.

    ``where``: paragraph id + span + ~8 quoted words. ``proposed_by``: code |
    model. ``questions``: the Q-codes that apply to this row and must be asked.
    ``changed``: the row differs from what the author last saw.
    """

    id: str  # R001...
    where: SourceLocation
    quote: str
    klass: str = "unknown"
    proposed_name: str | None = None
    type: FieldType | None = None
    format: str | None = None
    evidence: list[Evidence] = field(default_factory=list)
    occurrences: list[str] = field(default_factory=list)  # paragraph ids
    linked_to: list[str] = field(default_factory=list)  # row ids
    when_absent: str | None = None  # options: nothing | author_wording
    question: str | None = None
    questions: list[str] = field(default_factory=list)
    proposed_by: str = "code"
    single_source: bool = True
    candidate_ids: list[str] = field(default_factory=list)
    decision: Decision | None = None
    changed: bool = False


@dataclass
class ProposalTable:
    rows: list[ProposalRow] = field(default_factory=list)
    revision: int = 1


# --- S3 plan -----------------------------------------------------------------


@dataclass
class PlanEntry:
    """One accepted change. ``op``:
    wrap_variable | wrap_condition | remove_alternative | remove_scaffolding |
    insert_control | loop_rows. ``literal`` is the exact expected text at
    ``span``; ``tag`` the text inserted. ``block``: p | tr | tc | r | inline.
    ``format_policy``: uniform (default; refuse if mixed) | first_char."""

    row_id: str
    op: str
    paragraph_id: str
    span: list[int]
    literal: str
    tag: str
    expected_paragraph_text: str
    block: str = "inline"
    format_policy: str = "uniform"
    wording_origin: str | None = None  # author | model_accepted
    end_paragraph_id: str | None = None  # multi-paragraph conditions/loops


@dataclass
class TagPlan:
    base_source_id: str
    base_sha256: str
    entries: list[PlanEntry] = field(default_factory=list)
    scrub: list[str] = field(default_factory=list)  # ENG-18 declared removals
    metadata_decisions: dict[str, str] = field(
        default_factory=dict
    )  # item -> keep|remove


# --- S4 invariant ------------------------------------------------------------


@dataclass
class InvariantCheck:
    """``name`` from DESIGN.md §12.5; ``status``: PASS | FAIL | WARN."""

    name: str
    status: str
    part: str | None = None
    detail: str | None = None


@dataclass
class InvariantReport:
    result: str  # PASS | FAIL
    template_sha256: str
    base_sha256: str
    plan_sha256: str
    checks: list[InvariantCheck] = field(default_factory=list)
    unplanned: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # plan row ids not found


# --- S6 round trip -----------------------------------------------------------


@dataclass
class Deviation:
    """``label``: KNOWN | NOISE | UNEXPECTED. ``kind``: text |
    text_whitespace_only | formatting | ppr | numbering | table | section | part."""

    location: SourceLocation
    kind: str
    before: str | None
    after: str | None
    label: str
    reason: str | None = None  # row id or noise rule


@dataclass
class RoundTripResult:
    source_id: str
    answers_file: str
    deviations: list[Deviation] = field(default_factory=list)

    @property
    def unexpected(self) -> int:
        return sum(1 for d in self.deviations if d.label == "UNEXPECTED")


@dataclass
class ComboRender:
    """A branch combination no source shows, rendered for reading."""

    assignment: dict[str, Any]
    text_path: str
    findings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RoundTripReport:
    template_sha256: str
    results: list[RoundTripResult] = field(default_factory=list)
    combos: list[ComboRender] = field(default_factory=list)


# --- S7 freeze ---------------------------------------------------------------


@dataclass
class LeakFinding:
    file: str
    value: str  # shown masked in text output
    source_id: str


@dataclass
class FreezeRecord:
    pack: str
    version: str
    status: str  # ready
    approved_by: str
    approved_on: str
    template_sha256: str
    overlay_sha256: str
    engine_version: str
    pack_dir: str
    snapshot_dir: str  # templates/<pack>/versions/<version>/
    tests: list[str] = field(default_factory=list)
    leak_check: list[LeakFinding] = field(default_factory=list)
    scrubbed: list[str] = field(default_factory=list)
    reported: list[str] = field(default_factory=list)
    model_wording_rows: list[str] = field(default_factory=list)  # shown again at Gate 2
    provenance: list[str] = field(default_factory=list)  # source ids


# --- response payload --------------------------------------------------------


@dataclass
class StageReport:
    """Payload of every ``author`` command. ``table`` is the readable table the
    author sees (S3 proposal, S5 question table per decision 17), as rows of
    cells; ``files`` lists workspace files written."""

    stage: str
    status: str
    summary: list[str] = field(default_factory=list)
    table: list[list[str]] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    severity: Severity | None = None
