"""Derived interview state: reachability, index, asks, cards, progress,
review table (GEN-1, GEN-3, GEN-4). Owner: WP-F. Stdlib only."""

from __future__ import annotations

from dataclasses import dataclass, field

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile, JobStatus
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import (
    Ask,
    Card,
    FieldIndex,
    HiddenField,
    Progress,
    ReviewTable,
)


@dataclass
class InterviewView:
    status: JobStatus
    index: FieldIndex
    hidden: list[HiddenField] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    progress: Progress | None = None
    review: ReviewTable | None = None
    rules: list[Finding] = field(default_factory=list)  # RUL001/RUL002 -> rules:


def view(
    job: JobFile, compiled: CompiledTemplate, *, today: str, max_asks: int = 3
) -> InterviewView:
    """Compute everything a response shows. ``status`` becomes REVIEW when no
    reachable required value is missing/pending/unconfirmed and no rule error
    or unacked escalation remains; then ``review`` holds page 1 of the table.
    Next asks follow ``compiled.order`` from the first missing field's group;
    cards for choice/boolean asks, ``add_another`` for lists at/above min,
    ``confirm`` at review."""
    raise not_implemented("state.view")


def review_table(
    job: JobFile,
    compiled: CompiledTemplate,
    *,
    page: int = 1,
    changed_only: bool = False,
) -> ReviewTable:
    """Rows in ``compiled.order``; list items as ``Label 1``, ``Label 2``;
    paging by ``protocol.budget`` (DESIGN.md §10.5)."""
    raise not_implemented("state.review_table")
