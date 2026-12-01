"""Compiled-template cache (ENG-8, D13). Owner: WP-A2. Stdlib only.

Key = sha256 over ``COMPILED_SCHEMA``, ``ENGINE_VERSION``, the compiler
digest (:func:`compiler_digest`), template sha256 and overlay sha256 (or
``-``), joined by NUL. Never mtime. Location: first writable
of ``<pack>/.coquill/compiled.json``, then the caller's fallbacks (the job
folder when a job is in context, else ``<root>/.coquill/cache/<key>.json``).
A cache whose ``cache_key`` field differs from the computed key is ignored.
Writes are atomic (``util.atomic_write``).

``locations`` are file paths, tried in order. A corrupt file, a file of
another schema, or one whose ``cache_key`` differs is a miss, never an error.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from coquill_engine.schema.compiled import CompiledTemplate

#: Packages whose source decides what a compile produces (DESIGN §21 "Cache").
DIGEST_PACKAGES = ("template", "expr", "values", "schema")
_DIGEST: str | None = None


def compiler_digest() -> str:
    """sha256 over the source bytes of every module under ``template/``,
    ``expr/``, ``values/`` and ``schema/``, sorted by path, read through the
    package loader (``importlib.resources``), so it is the same from the
    source tree and from ``coquill.pyz``. Computed once per process."""
    global _DIGEST
    if _DIGEST is None:
        from importlib.resources import files

        root = files("coquill_engine")
        found: list[tuple[str, bytes]] = []

        def walk(node, rel: str) -> None:
            for child in node.iterdir():
                path = f"{rel}/{child.name}"
                if child.is_dir():
                    if child.name != "__pycache__":
                        walk(child, path)
                elif child.name.endswith(".py"):
                    found.append((path, child.read_bytes()))

        for pkg in DIGEST_PACKAGES:
            walk(root / pkg, pkg)
        h = hashlib.sha256()
        for path, data in sorted(found):
            h.update(path.encode("utf-8") + b"\0" + data + b"\0")
        _DIGEST = h.hexdigest()
    return _DIGEST


def cache_key(template_sha256: str, overlay_sha256: str | None) -> str:
    # Read at call time: a changed engine version, schema or compiler
    # source invalidates.
    import coquill_engine

    parts = [
        coquill_engine.COMPILED_SCHEMA,
        coquill_engine.ENGINE_VERSION,
        compiler_digest(),
        template_sha256,
        overlay_sha256 or "-",
    ]
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def read_cache(key: str, locations: list[Path]) -> CompiledTemplate | None:
    from coquill_engine.schema._base import loads

    for loc in locations:
        try:
            text = Path(loc).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        try:
            compiled = loads(CompiledTemplate, text)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if getattr(compiled, "cache_key", None) == key and isinstance(
            compiled, CompiledTemplate
        ):
            return compiled
    return None


def write_cache(compiled: CompiledTemplate, locations: list[Path]) -> Path | None:
    """Write to the first writable location; None if none is writable (not an error)."""
    from coquill_engine import util
    from coquill_engine.schema._base import dumps

    data = dumps(compiled).encode("utf-8")
    for loc in locations:
        loc = Path(loc)
        try:
            loc.parent.mkdir(parents=True, exist_ok=True)
            util.atomic_write(loc, data)
        except OSError:
            continue
        return loc
    return None
