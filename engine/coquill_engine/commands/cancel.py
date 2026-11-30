"""``cancel`` (interview mode). Owner: WP-D.

``cancel <job>``: status cancelled; record kept. Exit 0 / 12 if done.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("cancel")
