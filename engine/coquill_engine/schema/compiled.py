"""The compiled template (``.coquill/compiled.json``). FROZEN (DESIGN.md §4).

Produced by ``template.compiler.compile_pack``; read by everything at interview
time. It is a cache, not a contract: it is rebuilt whenever
``cache_key`` changes, and nothing outside the engine reads it.

Expressions are stored as :class:`ExprRef` (canonical Jinja source plus the
names it reads). Evaluation always goes through ``expr.evaluate`` with the
render context, never through a second interpreter (DESIGN.md §5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.schema.common import (
    FieldType,
    Severity,
    SourceLocation,
    TemplateStatus,
)
from coquill_engine.schema.lint import Finding


@dataclass
class ExprRef:
    """A restricted expression in canonical Jinja syntax.

    ``src`` is produced by ``expr.model.to_source`` and is stable: equal
    expressions have equal ``src``. ``names`` are the dotted value paths read
    (``seat``, ``item.due_date``); loop built-ins (``loop.index``) are excluded.
    """

    src: str
    names: list[str] = field(default_factory=list)


@dataclass
class ChoiceSpec:
    """One allowed value of a ``choice`` field.

    ``derived`` is True when a template test (``x == 'key'`` / ``x in [...]``)
    names it; False when it comes only from the overlay. ``tested_at`` lists
    the tests' locations (used by lint TPL013/TPL014).
    """

    key: str
    label: str
    help: str | None = None
    derived: bool = True
    tested_at: list[SourceLocation] = field(default_factory=list)


@dataclass
class Occurrence:
    """One place a field is used.

    ``kind``: ``output`` (``{{ x }}``), ``test`` (in an if/elif test),
    ``iterate`` (``for item in x``), ``filter_arg``.
    ``when`` is the conjunction of enclosing tests at that place (None = always).
    """

    kind: str
    location: SourceLocation
    when: ExprRef | None = None
    filters: list[str] = field(default_factory=list)


@dataclass
class FieldSpec:
    """One field the interview may ask for (or one item field of a loop).

    Derivation order for every attribute: overlay value if given, else what the
    template implies, else a name-based default (DESIGN.md §4.3). The ``*_source``
    attributes say which won.

    ``required``: True for every reachable field unless the overlay says
    ``required: false`` (booleans with a default and fields with
    ``may_stay_pending`` included).
    ``when``: reachability, the OR over all occurrences of each occurrence's
    ``when``; None means always reachable. A loop item field's ``when`` may read
    ``<loop_var>.<attr>`` and is evaluated per item.
    ``default``: canonical value, or the token ``"today"`` for dates.
    ``open_choice``: an ``else`` branch exists, so a value outside ``choices``
    is legal for a choice field only if the overlay declares it.
    ``gates``: names of fields whose ``when`` reads this field (it is a gate iff
    non-empty).
    """

    name: str
    type: FieldType
    type_source: str = "default"  # overlay | template | name_suffix | default
    required: bool = True
    label: str = ""
    ask: str = ""
    help: str | None = None
    example: str | None = None
    default: Any = None
    default_source: str | None = None  # overlay | None
    format: str | None = None
    currency: str | None = None
    display: str | None = None  # choice fields: "key" (default) | "label"
    choices: list[ChoiceSpec] = field(default_factory=list)
    open_choice: bool = False
    when: ExprRef | None = None
    gates: list[str] = field(default_factory=list)
    group: str | None = None
    order: int = 0
    multiline: bool = False
    may_stay_pending: bool = (
        False  # finish (not only --draft) may print [PENDING: label]
    )
    enriched: bool = False  # the overlay mentions it
    occurrences: list[Occurrence] = field(default_factory=list)
    # LIST only
    loop_var: str | None = None
    min_items: int | None = None
    max_items: int | None = None
    item_fields: dict[str, FieldSpec] = field(default_factory=dict)


@dataclass
class TreeNode:
    """The template's control structure, in document order.

    ``kind``:
      * ``if``  -- ``branches`` holds one :class:`Branch` per if/elif/else
      * ``for`` -- ``target`` (loop var), ``iter`` (list field), ``body``
      * ``out`` -- ``expr`` printed, ``filters`` applied
    ``block`` is the docxtpl tag form: ``p``, ``tr``, ``tc``, ``r`` or ``inline``.
    """

    kind: str
    location: SourceLocation
    block: str = "inline"
    branches: list[Branch] = field(default_factory=list)
    target: str | None = None
    iter: str | None = None
    body: list[TreeNode] = field(default_factory=list)
    expr: ExprRef | None = None
    filters: list[str] = field(default_factory=list)


@dataclass
class Branch:
    """``test`` is None for ``else``. ``effective`` is the branch's full
    condition (``not t1 and t2`` for an elif), which is what reachability uses."""

    test: ExprRef | None
    effective: ExprRef
    body: list[TreeNode] = field(default_factory=list)


@dataclass
class RuleSpec:
    """Overlay cross-field rule. ``severity`` is error, warning or escalate."""

    id: str
    check: ExprRef
    message: str
    severity: Severity = Severity.ERROR
    when: ExprRef | None = None
    fields: list[str] = field(default_factory=list)


@dataclass
class ComputedSpec:
    """Overlay computed value: arithmetic allowed here, never in the template."""

    name: str
    expr: ExprRef
    type: FieldType | None = None
    format: str | None = None


@dataclass
class GroupSpec:
    id: str
    title: str
    fields: list[str] = field(default_factory=list)


@dataclass
class TemplateInfo:
    file: str  # file name inside the pack
    sha256: str
    size: int
    parts: list[str] = field(default_factory=list)  # parts the reader read


@dataclass
class OverlayInfo:
    """What the overlay says about the pack, after drift handling (ENG-7).

    ``status`` is the *effective* status: ``needs_review`` when the overlay says
    ``ready`` but ``approved.template_sha256`` differs from the template's hash.
    """

    file: str | None
    sha256: str | None
    schema: int | None
    display_name: str
    status: TemplateStatus = TemplateStatus.DRAFT
    declared_status: TemplateStatus | None = None
    approved_match: bool | None = None
    approved_by: str | None = None
    approved_on: str | None = None
    version: str | None = None
    review_required: bool = False
    aliases: list[str] = field(default_factory=list)
    description: str | None = None
    locale: str = "en-SG"
    timezone: str | None = None
    category: str | None = None


@dataclass
class CompiledTemplate:
    """Everything the interview needs, derived from template + overlay.

    ``order`` lists top-level field names in asking order (overlay groups, else
    document order of first occurrence). ``findings`` holds every lint finding of
    every severity; compilation raises ``LintErrors`` instead of returning when
    any finding is an error, unless ``compile_pack(..., allow_errors=True)``.
    """

    schema: str
    engine_version: str
    cache_key: str
    pack: str
    template: TemplateInfo
    overlay: OverlayInfo
    fields: dict[str, FieldSpec] = field(default_factory=dict)
    tree: list[TreeNode] = field(default_factory=list)
    groups: list[GroupSpec] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    rules: list[RuleSpec] = field(default_factory=list)
    computed: dict[str, ComputedSpec] = field(default_factory=dict)
    naming: str | None = None
    hints: list[dict[str, str]] = field(default_factory=list)
    scrub_keep: list[str] = field(default_factory=list)  # overlay scrub.keep
    scrub_remove: list[str] = field(default_factory=list)  # overlay scrub.remove
    tagged_properties: list[str] = field(
        default_factory=list
    )  # core:title... that held a tag
    findings: list[Finding] = field(default_factory=list)
    compiled_at: str = ""
