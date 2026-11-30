"""Review copy highlighting (GEN-13). Owner: WP-C2. Uses ``ox``.

The renderer renders a second time with ``mark=True`` wrappers, so every
filled value is enclosed in U+E000 ... U+E001. :func:`highlight_marked` splits
the runs at the sentinels, applies ``w:highlight w:val="yellow"`` to the value
runs and removes the sentinels. Answers can never contain the sentinels
(``values.normalise`` strips them).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented


def highlight_marked(docx: Path, out: Path) -> int:
    """Returns the number of values highlighted."""
    raise not_implemented("highlight_marked")
