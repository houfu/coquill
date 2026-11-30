"""AUT-13 redline (code only in Stage 1) and CoQuill's own accept. Owner: WP-I.

Redline: del/ins pairs authored "CoQuill" plus one comment per row; comments
never name another matter (cite "precedent #2, <clause>"). Accept: accepts
only CoQuill's changes, strips comments, refuses if other authors' changes
remain, then re-runs the invariant check.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def make_redline(base, plan, out):
    """Writes build/redline.docx."""
    raise not_implemented("authoring.redline.make_redline")


def accept(redline, out, plan):
    """-> template path; raises InvariantFailed / StateConflict."""
    raise not_implemented("authoring.redline.accept")
