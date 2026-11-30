"""``author tag`` (author mode). Owner: WP-I.

``author tag author/<pack>``: S4 tag + invariant check. Exit 13 on refusal or failed check.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author tag")
