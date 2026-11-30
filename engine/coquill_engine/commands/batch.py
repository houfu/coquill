"""``batch`` (interview mode). Owner: WP-L.

``batch <template> --rows FILE.csv [--map FILE.yaml] [--draft]``: one unattended job per CSV row (UTF-8, header row; list columns ``list[1].attr``). Payload BatchSummary. Exit 0 all rendered / 3 any incomplete.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("batch")
