"""``resume`` (interview mode). Owner: WP-D.

``resume <job-file> [--template PATH]``: import an attached job file (no-folder case, GEN-14) and print the resume card.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("resume")
