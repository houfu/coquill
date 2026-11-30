"""``migrate`` (admin mode). Owner: WP-K.

``migrate <pack> [--write] [--typed]``: dry run prints the overlay (ENG-11).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("migrate")
