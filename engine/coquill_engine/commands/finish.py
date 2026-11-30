"""``finish`` (interview mode). Owner: WP-L.

``finish <job> [--draft] [--no-pdf] [--review-copy]``. Exit 0 / 3 (gaps listed) / 9 / 10 / 11. State done on success; ``handoff: pdf`` when PDF failed.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("finish")
