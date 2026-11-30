"""``adopt``: an existing hand-tagged template enters authoring at S5 (AUT-2).
Owner: WP-K.

Takes the intake provenance body for its one source (the template), so
freeze's AUT-16 check can pass. Lints the pack (errors block), creates ``author/<pack>`` with the template as
base and the S4 output (no tag plan: the invariant check is not applicable
and is recorded as such), drafts an overlay skeleton from the compiled
fields, proposes ``review: required`` when meta.category is legal or the
template looks legal (party/governing-law/execution vocabulary).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented


def adopt(paths, pack_dir: Path, *, provenance: dict, now: str):
    """-> schema.authoring.StageReport."""
    raise not_implemented("adopt")
