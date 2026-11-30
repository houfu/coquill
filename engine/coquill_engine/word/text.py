"""Plain-text rendition of a .docx (§5.7: graders read text). Owner: WP-C2.
zipfile + ElementTree only."""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented


def docx_to_text(docx: Path) -> str:
    """Body paragraphs in order, tables as tab-separated cells, then headers,
    footers and footnotes under ``--- header1 ---`` style separators. Line
    breaks -> \n, tabs -> \t. Deterministic (used by golden tests)."""
    raise not_implemented("docx_to_text")
