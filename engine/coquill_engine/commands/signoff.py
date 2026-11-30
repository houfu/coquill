"""``signoff`` (interview mode). Owner: WP-L.

``signoff <job> [--by NAME]``; body (preferred) ``by: <name>`` then ``!end``. Records reviewer, time, output hash; renames ``_DRAFT`` outputs to final (GEN-10). Exit 12 for unattended jobs, packs without review, or no output.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("signoff")
