"""``fill`` (interview mode). Owner: WP-L.

``fill <template> --answers FILE [--draft] [--no-pdf]``: unattended (never asks, cannot sign off). Answers: YAML/JSON mapping; lists as lists of mappings. Exit 0 rendered / 3 incomplete (missing listed).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("fill")
