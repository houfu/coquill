"""``author extract`` (author mode). Owner: WP-G.

``author extract author/<pack>``: S1 for every source.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author extract")
