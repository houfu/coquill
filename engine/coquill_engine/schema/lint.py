"""Lint finding and registry-entry shapes. FROZEN (DESIGN.md §6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from coquill_engine.schema.common import Severity, SourceLocation


@dataclass(frozen=True)
class LintCode:
    """One entry of :data:`coquill_engine.lint.registry.REGISTRY`.

    ``message`` and ``fix`` are ``str.format`` templates over the finding's
    ``data``. ``stage`` says when it is checked: ``pack`` (choosing the file),
    ``compile`` (syntax tree), ``structure`` (Word structure at compile time),
    ``overlay`` (overlay schema and drift), ``naming`` (AUT-14), ``render``
    (post-render output checks), ``rule`` (overlay rules at finish), ``source``
    (authoring census). ``requirements`` lists the PRD IDs it proves.
    The template-language reference is generated from these fields.
    """

    code: str
    severity: Severity
    stage: str
    title: str
    message: str
    fix: str | None
    requirements: tuple[str, ...]
    doc: str = ""


@dataclass
class Finding:
    """A lint finding or a check result.

    ``code`` must exist in the registry; ``severity`` normally equals the
    registry severity, except for ``RUL001`` whose severity is the rule's own.
    ``subject`` is the field, rule or part the finding is about.
    """

    code: str
    severity: Severity
    message: str
    location: SourceLocation | None = None
    fix: str | None = None
    subject: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class LintReport:
    pack: str
    template_sha256: str | None
    overlay_sha256: str | None
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.ERROR]
