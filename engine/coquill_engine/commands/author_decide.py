"""``author decide`` (author mode). Owner: WP-H.

``author decide author/<pack> [--check]``: YAML body of decisions (one per row id) -> S3; --check runs Gate 1 (exit 13 when it cannot pass).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author decide")
