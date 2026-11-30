"""``notice`` (admin mode). Owner: WP-D.

``notice [--role lawyer|supervised|self]``: without --role prints the notice; with it records the acknowledgement (GEN-16).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("notice")
