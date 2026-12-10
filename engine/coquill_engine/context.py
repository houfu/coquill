"""Per-invocation context handed to every command. Owner: frozen (architect).
Stdlib only."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import BinaryIO

from coquill_engine.paths import ProjectPaths


@dataclass
class RunContext:
    """``paths`` is None only for ``doctor`` when discovery itself failed.
    ``now`` honours ``COQUILL_NOW``. ``stdin`` is the raw byte stream (commands
    read bodies only through ``job.setgrammar.read_body``). ``json`` selects the
    JSON formatter. ``argv`` is kept for the record."""

    paths: ProjectPaths | None
    now: dt.datetime
    stdin: BinaryIO
    json: bool
    argv: list[str]
