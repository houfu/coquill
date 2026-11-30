"""S1 extract: paragraph model with stable ids and signals (AUT-3). Owner: WP-G.

Uses ``word.ox`` to read runs (merging fragmented runs into RunSpans by
formatting signature, rsids/proofErr ignored), numbering, fields, bookmarks,
comments, highlights, hidden text; then ``authoring.brackets`` and the other
signal detectors.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def extract(ws, source_id: str):
    """-> schema.authoring.ParagraphModel, written to extract/<id>.json."""
    raise not_implemented("authoring.extract.extract")
