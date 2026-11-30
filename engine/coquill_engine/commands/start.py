"""``start`` (interview mode). Owner: WP-D.

``start <template> [--from-job JOB] [--in FILE]``. Body optional (empty = no values; ``!turn`` optional, default 1). Retried identical start returns the same job (replayed). Warns on non-ready packs (GEN-5). Shows the first-run notice when no acknowledgement exists. Exit 0 / 4 (some lines rejected) / 9 (template invalid).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("start")
