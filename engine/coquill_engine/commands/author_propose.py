"""``author propose`` (author mode). Owner: WP-H.

``author propose author/<pack> [--in FILE]``: no body -> code candidates (S2 code part); YAML body of rows -> recorded proposals (S2 model part).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author propose")
