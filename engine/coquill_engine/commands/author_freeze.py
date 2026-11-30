"""``author freeze`` (author mode). Owner: WP-J.

``author freeze author/<pack> --version X.Y.Z``; body ``by: <name>`` then ``!end``. Gate 2 (S7).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author freeze")
