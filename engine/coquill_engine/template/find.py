"""Rank packs against a request (``find``; GEN-5). Owner: WP-D (interview commands).

Deterministic, stdlib only (difflib + token overlap over pack name,
display_name, aliases, description). ``exact``: the request names a pack or
an alias exactly (case/punctuation-insensitive); ``probable``: top score >= 0.6
and >= 0.2 ahead of the next; ``weak``: top >= 0.3; ``none`` otherwise.
Reads overlays (meta only) and never compiles.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import FindResult


def find(request: str, search_dirs: list[Path], *, limit: int = 5) -> FindResult:
    raise not_implemented("find")
