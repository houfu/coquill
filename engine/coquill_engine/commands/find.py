"""``find`` (admin mode). Owner: WP-D.

``find ["<request>"]``. Body (preferred): the user's request as plain text (``request: <text>`` line or free text), then ``!end``. Payload FindResult; state info. Exit 0 always (``match: none`` is not an error).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("find")
