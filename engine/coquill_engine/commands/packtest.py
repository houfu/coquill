"""``test`` (admin mode). Owner: WP-K.

``test <pack>``: run the pack's regression tests. Exit 0 / 11 on any mismatch.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("test")
