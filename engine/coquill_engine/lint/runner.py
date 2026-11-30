"""Run every lint stage over a pack. Owner: WP-B (overlay & lint).

Stdlib + vendored YAML/Jinja2 at call time; reaches Word only through
``template.compiler`` (which goes through the reader).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.lint import LintReport


def lint_pack(pack_dir: Path, *, project_root: Path | None = None) -> LintReport:
    """All findings for one pack: PCK, TPL, DOC, OVL, NAM (DESIGN.md §6).

    Never raises for findings; raises only NotFound / DependencyMissing.
    Runs ``template.compiler.compile_pack(..., allow_errors=True)`` and returns
    its findings plus naming lint. Sorted by (severity, part, paragraph, code).
    """
    raise not_implemented("lint_pack")


def lint_library(templates_dir: Path) -> list[LintReport]:
    """``lint <dir> --all`` (AUT-12 library script): one report per pack folder."""
    raise not_implemented("lint_library")
