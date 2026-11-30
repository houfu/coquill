"""Overlay loading, validation, merge and drift (ENG-7). Owner: WP-B.

Imports vendored PyYAML inside :func:`load_overlay` (safe_load only).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.overlay import Overlay


def load_overlay(path: Path) -> tuple[Overlay, list[Finding]]:
    """YAML -> Overlay. OVL001 for unknown keys/bad values, OVL006 for
    structure keys, OVL012 for a schema other than 3. Locations carry YAML lines.
    A plain-string computed value becomes ``OverlayComputed(expr=...)``."""
    raise not_implemented("load_overlay")


def merge(
    compiled: CompiledTemplate, overlay: Overlay | None, *, template_sha256: str
) -> list[Finding]:
    """Apply the overlay to the derived fields in place (DESIGN.md §4.3 and
    §7.2): wording, choices, defaults, formats, order, groups, rules, computed,
    naming, review, meta. Emits OVL002/003/004/005/007-011/013. Sets the
    effective status (``ready`` -> ``needs_review`` on hash mismatch)."""
    raise not_implemented("overlay.merge")


def dump_overlay(overlay: Overlay) -> str:
    """YAML text in a stable key order (used by migrate, adopt, enrich)."""
    raise not_implemented("dump_overlay")
