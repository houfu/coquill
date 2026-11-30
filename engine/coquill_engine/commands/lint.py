"""``lint`` (admin mode). Owner: WP-B.

``lint <pack|dir> [--all]``: payload LintReport (or a list with --all). Exit 0 / 9 when any error.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("lint")
