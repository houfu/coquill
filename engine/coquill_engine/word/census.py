"""Construct census (AUT-3 S0; ENG-15 refusals). Owner: WP-C2.

Reads with zipfile + ElementTree (no lxml needed), so S0 works wherever the
engine runs. Dispositions and constructs: DESIGN.md §12.2.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.authoring import CensusReport


def census(path: Path, *, source_id: str) -> CensusReport:
    raise not_implemented("census")
