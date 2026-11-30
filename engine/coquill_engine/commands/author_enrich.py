"""``author enrich`` (author mode). Owner: WP-J.

``author enrich author/<pack> [--in FILE]``: YAML overlay draft body -> compile, lint, question table (S5).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author enrich")
