"""Build the ONE context used by gate evaluation, rules and rendering
(DESIGN.md §5.2). Owner: WP-C3. Stdlib + values.

The renderer takes a ``schema.job.JobFile`` (in memory) and a
``CompiledTemplate``; it never touches the job store.
"""

from __future__ import annotations

from typing import Any

from coquill_engine.errors import not_implemented
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile


def build_context(
    job: JobFile, compiled: CompiledTemplate, *, mode: str = "final", mark: bool = False
) -> dict[str, Any]:
    """``mode``:
    * ``final``: every reachable required value must be SET (else IncompleteError);
      unreachable fields are *absent* from the context (StrictUndefined then
      proves no closed branch printed them).
    * ``draft``: pending/missing reachable values become PendingValue.
    * ``gate``: interview-time; unanswered names are simply absent; callers use
      ``expr.evaluate.truth`` with ``answered``.
    Values are wrapped by ``values.display.wrap``; lists are lists of dicts of
    wrappers; computed values are evaluated last, in declaration order.
    ``mark`` sets review-copy sentinels."""
    raise not_implemented("build_context")


def answered(job: JobFile) -> set[str]:
    """Names whose entry state is SET or SKIPPED (falsy), plus every field
    with an author default and no entry (answered by its default from the
    start; DESIGN.md §5.3). Item fields as ``<list>[<i>].<attr>``."""
    raise not_implemented("answered")
