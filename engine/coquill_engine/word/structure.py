"""ENG-17 structural checks on rendered output, and the compile-time lint
that predicts them. Owner: WP-C2. Output checks use zipfile + ElementTree only.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.reader import TemplateSource
from coquill_engine.schema.compiled import TreeNode


def check_output(docx: Path, *, expected_sections: int | None = None) -> list[Finding]:
    """OUT003 empty cell, OUT004 rowless table, OUT005 duplicate bookmark /
    comment / revision / footnote-reference / w14:paraId ids and bookmark
    names, OUT006 orphan range ends, OUT007 section count, OUT009 text-box
    Choice/Fallback disagreement, OUT001 leftover tags (ASCII and look-alikes),
    OUT002 blank residue, OUT008 scaffolding residue."""
    raise not_implemented("check_output")


def lint_structure(source: TemplateSource, tree: list[TreeNode]) -> list[Finding]:
    """DOC001-DOC020 from ParagraphFacts + the compiled tree (which paragraphs
    lie inside which condition/loop, by paragraph index)."""
    raise not_implemented("lint_structure")
