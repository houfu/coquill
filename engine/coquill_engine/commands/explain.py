"""``explain`` (interview mode). Owner: WP-D.

``explain <job> <field>``. Payload ExplainResult. Exit 0 / 6.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("explain")
