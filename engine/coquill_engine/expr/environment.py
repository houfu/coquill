"""The ONE Jinja environment factory. Owner: WP-A2.

Compiler, gate evaluator, rule checker, computed values, naming and the
renderer all get their environment here, so a template parses and evaluates
the same way everywhere (DESIGN.md §5).

Imports vendored Jinja2 inside functions only.
"""

from __future__ import annotations

from typing import Any

#: Jinja tests allowed (others are TPL020).
ALLOWED_TESTS: frozenset[str] = frozenset()

PURPOSES = ("render", "compile", "evaluate")


def _finalize(obj: Any) -> Any:
    # Looked up at call time so the values package can be swapped in tests and
    # the environment never holds a stale reference.
    from coquill_engine.values import display

    return display.finalize(obj)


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
    if purpose not in PURPOSES:
        raise ValueError(f"unknown environment purpose {purpose!r}")
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    from coquill_engine.values.filters import FILTERS

    env = ImmutableSandboxedEnvironment(
        autoescape=True,
        undefined=StrictUndefined,
        finalize=_finalize,
        extensions=(),
    )
    env.filters.clear()
    env.filters.update(FILTERS)
    for name in list(env.tests):
        if name not in ALLOWED_TESTS:
            del env.tests[name]
    env.globals.clear()
    env.coquill_purpose = purpose  # type: ignore[attr-defined]
    return env
