"""The ONE Jinja environment factory. Owner: WP-A2.

Compiler, gate evaluator, rule checker, computed values, naming and the
renderer all get their environment here, so a template parses and evaluates
the same way everywhere (DESIGN.md §5).

Imports vendored Jinja2 inside functions only.
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import not_implemented

#: Jinja tests allowed (others are TPL020).
ALLOWED_TESTS: frozenset[str] = frozenset()


def make_environment(*, purpose: str = "render") -> Any:
    """Return a ``jinja2.sandbox.ImmutableSandboxedEnvironment`` with:

    * ``autoescape=True`` (values escaped for XML; D4),
    * ``undefined=StrictUndefined`` (D5),
    * the fixed filter set of ``values.filters.FILTERS`` and nothing else
      (Jinja's default filters are removed, then ours are added),
    * ``tests`` emptied except :data:`ALLOWED_TESTS`, ``globals`` emptied,
    * ``finalize=values.display.finalize`` (prints wrapper values in their display form),
    * docxtpl-compatible delimiters (defaults).

    ``purpose``: render | compile | evaluate. Identical configuration; the
    argument exists only for error messages.
    """
    raise not_implemented("make_environment")
