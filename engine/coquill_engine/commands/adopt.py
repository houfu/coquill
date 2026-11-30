"""``adopt`` (author mode). Owner: WP-K.

``adopt <pack> [--in F]``; body: the intake provenance YAML for the one
source. Lint, then a workspace at S5 (AUT-2). Mode author.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("adopt")
