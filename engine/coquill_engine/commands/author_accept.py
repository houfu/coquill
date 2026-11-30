"""``author accept`` (author mode). Owner: WP-I.

``author accept author/<pack> [--redline FILE]``: CoQuill's accept of its own changes, then verify.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author accept")
