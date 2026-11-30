"""``status`` (interview mode). Owner: WP-D.

``status`` (list; state info, payload StatusList incl. stale >30 days) or ``status <job> [--table N]`` (resume card <= 400 tokens, or page N of the review table).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("status")
