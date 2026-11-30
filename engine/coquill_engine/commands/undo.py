"""``undo`` (interview mode). Owner: WP-D.

``undo <job> [--turn N]``: revert turn N (idempotent repeat) or the last applied turn (DESIGN.md §9.5).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("undo")
