"""``author intake`` (author mode). Owner: WP-G.

``author intake <pack> --source FILE... --base FILE``; body YAML provenance per source (origin, licence, attribution, share_scope, reuse {basis, quote}) then ``!end``. S0.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("author intake")
