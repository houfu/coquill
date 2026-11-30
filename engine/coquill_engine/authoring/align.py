"""Multi-source alignment (AUT-11). Owner: WP-H.

Paragraph alignment (difflib on texts; best-ratio pairing inside replace
blocks, as spike 2 ``compare.py``), word-level diffs -> varying spans,
present-or-absent blocks, repeated groups. A source sharing under 50% of
paragraphs with the base is SRC009.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def align(models: list):
    """-> schema.authoring.CandidateSet."""
    raise not_implemented("authoring.align.align")
