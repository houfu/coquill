"""Overlay ``coquill.yaml``, schema version 3. FROZEN (DESIGN.md §7).

``template.overlay.load_overlay`` parses YAML into these classes. Keys not
listed here are lint error OVL001 (typo protection), except the structure keys
in :data:`STRUCTURE_KEYS`, which are OVL006 ("the overlay never restates
structure the template already expresses").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.schema.common import FieldType, Severity, TemplateStatus

#: Keys that would restate template structure. Any of them on a field, group or
#: at top level is OVL006 (error).
STRUCTURE_KEYS = frozenset(
    {
        "when",
        "condition",
        "conditional",
        "visible_if",
        "gate",
        "depends_on",
        "loop",
        "variables",
    }
)


@dataclass
class Approval:
    by: str
    on: str  # ISO date
    template_sha256: str


@dataclass
class PackProvenance:
    """AUT-16 pack metadata. ``share_scope``: private | firm | public."""

    source: str
    licence: str | None = None
    attribution: str | None = None
    share_scope: str = "private"


@dataclass
class OverlayMeta:
    display_name: str | None = None
    description: str | None = None
    aliases: list[str] = field(default_factory=list)
    category: str | None = None  # legal | general; adopt proposes review for legal
    locale: str = "en-SG"  # 4.0 parses en-SG only (DESIGN.md §8.3)
    timezone: str | None = None  # IANA name; default Asia/Singapore for en-SG
    version: str | None = None  # semver of the pack
    status: TemplateStatus = TemplateStatus.DRAFT
    approved: Approval | None = None
    provenance: PackProvenance | None = None


@dataclass
class OverlayChoice:
    label: str | None = None
    help: str | None = None


@dataclass
class OverlayField:
    """Author-reviewed wording and settings for one field (or loop item field).

    ``type`` may only *narrow* what the template implies (DESIGN.md §4.3 table);
    a contradiction is DriftConflict (OVL004). ``choices`` may add keys no branch
    tests (they become ``derived=False``). ``fields`` is for loops only.
    """

    label: str | None = None
    ask: str | None = None
    help: str | None = None
    example: str | None = None
    type: FieldType | None = None
    required: bool | None = None
    default: Any = None
    format: str | None = None
    currency: str | None = None
    display: str | None = None
    multiline: bool | None = None
    may_stay_pending: bool | None = None
    choices: dict[str, OverlayChoice] = field(default_factory=dict)
    min_items: int | None = None
    max_items: int | None = None
    fields: dict[str, OverlayField] = field(default_factory=dict)


@dataclass
class OverlayGroup:
    id: str
    title: str
    fields: list[str] = field(default_factory=list)


@dataclass
class OverlayRule:
    """``check`` and ``when`` use the expression language of DESIGN.md §5."""

    id: str
    check: str
    message: str
    severity: Severity = Severity.ERROR
    when: str | None = None
    fields: list[str] = field(default_factory=list)


@dataclass
class OverlayComputed:
    expr: str
    type: FieldType | None = None
    format: str | None = None


@dataclass
class OverlayHint:
    field: str
    note: str


@dataclass
class OverlayScrub:
    """ENG-18: extra metadata to keep (``keep``) or remove (``remove``) beyond
    the declared default list in ``word.scrub.DEFAULT_SCRUB``."""

    keep: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)


@dataclass
class Overlay:
    coquill: int = 3
    meta: OverlayMeta = field(default_factory=OverlayMeta)
    naming: str | None = None  # Jinja expression template over fields + filters
    review: str = "none"  # "required" | "none"
    fields: dict[str, OverlayField] = field(default_factory=dict)
    groups: list[OverlayGroup] = field(default_factory=list)
    rules: list[OverlayRule] = field(default_factory=list)
    computed: dict[str, OverlayComputed] = field(default_factory=dict)
    hints: list[OverlayHint] = field(default_factory=list)
    scrub: OverlayScrub = field(default_factory=OverlayScrub)
    #: Dotted key path (``fields.payment_method.choices.cheque``) -> 1-based
    #: YAML line, filled by ``template.overlay.load_overlay`` for finding
    #: locations. Not part of the YAML; never written back.
    lines: dict[str, int] = field(default_factory=dict)
