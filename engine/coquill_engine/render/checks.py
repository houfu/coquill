"""Pre-render completeness and rules (ENG-4). Owner: WP-C3."""

from __future__ import annotations

from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import Gap
from coquill_engine.errors import not_implemented


def completeness(
    job: JobFile, compiled: CompiledTemplate, *, draft: bool = False
) -> list[Gap]:
    """Gaps: missing required reachable values, pending (unless draft),
    needs_confirm values (suggested/tool/job/ambiguous: GEN-4), min_items,
    pending gates (even in draft), escalate rules without ack."""
    raise not_implemented("completeness")


def evaluate_rules(job: JobFile, compiled: CompiledTemplate) -> list[Finding]:
    """RUL001 per failed rule (severity = rule severity); RUL002 for an
    unacknowledged failed escalate rule."""
    raise not_implemented("evaluate_rules")
