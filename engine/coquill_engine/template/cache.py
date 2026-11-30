"""Compiled-template cache (ENG-8, D13). Owner: WP-A2. Stdlib only.

Key = sha256 over ``COMPILED_SCHEMA``, ``ENGINE_VERSION``, template sha256 and
overlay sha256 (or ``-``), joined by NUL. Never mtime. Location: first writable
of ``<pack>/.coquill/compiled.json``, then the caller's fallbacks (the job
folder when a job is in context, else ``<root>/.coquill/cache/<key>.json``).
A cache whose ``cache_key`` field differs from the computed key is ignored.
Writes are atomic (``util.atomic_write``).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate


def cache_key(template_sha256: str, overlay_sha256: str | None) -> str:
    raise not_implemented("cache_key")


def read_cache(key: str, locations: list[Path]) -> CompiledTemplate | None:
    raise not_implemented("read_cache")


def write_cache(compiled: CompiledTemplate, locations: list[Path]) -> Path | None:
    """Write to the first writable location; None if none is writable (not an error)."""
    raise not_implemented("write_cache")
