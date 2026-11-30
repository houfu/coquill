"""Template -> CompiledTemplate (ENG-1, ENG-2). Owner: WP-A2.

Depends on ``schema.reader.TemplateSource`` only; obtains it from
``word.adapter.read_template`` (or the ENG-16 reader) via
``word.reader_for()``. Walks each part's Jinja AST (vendored Jinja2, parsed
by ``expr.environment``), builds fields, tree, reachability and findings,
merges the overlay (``template.overlay.merge``) and runs naming lint.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.overlay import Overlay
from coquill_engine.schema.reader import TemplateSource
from coquill_engine.template.pack import Pack


def compile_pack(
    pack: Pack, *, cache_dirs: list[Path] | None = None, allow_errors: bool = False
) -> CompiledTemplate:
    """Cached compile. Computes the cache key (``template.cache.cache_key``),
    returns the cached file when valid, else reads, compiles and stores.
    Raises LintErrors when any finding is an error and ``allow_errors`` is
    False; DriftConflict for OVL004; DependencyMissing when the cache misses
    and no reader is available."""
    raise not_implemented("compile_pack")


def compile_source(
    source: TemplateSource,
    overlay: Overlay | None,
    *,
    pack_name: str,
    overlay_sha256: str | None,
) -> CompiledTemplate:
    """Pure function (no I/O): the whole derivation of DESIGN.md §4.3."""
    raise not_implemented("compile_source")
