"""The finish pipeline (ENG-3, ENG-4, ENG-14, GEN-9). Owner: WP-C3.

Order (DESIGN.md §9.7): completeness -> rules -> build context -> strict
render (adapter, sandboxed env) -> scrub (ENG-18) -> structural + output
checks (ENG-17, ENG-4) -> text rendition -> review copy (if asked) -> PDF
(soft). Any failure leaves no output file (``.partial`` names, renamed at
the end). ``render_job`` never writes the record and never mutates the job:
the command appends events, sets status, calls ``render.record.write_record``,
then saves (DESIGN.md §9.7).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile, OutputRecord
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import Handoff


@dataclass
class RenderOutcome:
    outputs: list[OutputRecord] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    handoffs: list[Handoff] = field(default_factory=list)


def output_stem(job: JobFile, compiled: CompiledTemplate) -> str:
    """Overlay ``naming`` rendered with the shared env (slug/iso filters),
    else the job id; ``_v<n>`` appended for version > 1; ``_DRAFT`` appended
    when the pack requires review and no sign-off exists (GEN-9)."""
    raise not_implemented("output_stem")


def render_job(
    job: JobFile,
    compiled: CompiledTemplate,
    template: Path,
    job_dir: Path,
    *,
    draft: bool = False,
    pdf: bool = True,
    review_copy: bool = False,
) -> RenderOutcome:
    """Raises IncompleteError (gaps), RenderError family, DependencyMissing.
    Does not mutate ``job``; the caller records outputs and events."""
    raise not_implemented("render_job")
