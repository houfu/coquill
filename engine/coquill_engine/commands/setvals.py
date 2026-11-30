"""``set`` (interview mode). Owner: WP-D.

``set <job> [--in FILE]``. Body required with ``!turn n``. Exit 0 / 4 / 5 / 8 / 12 (cancelled or done: reopen first).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("set")
