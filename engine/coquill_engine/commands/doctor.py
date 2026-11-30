"""``doctor`` (admin mode). Owner: WP-L.

``doctor``: environment report (ENG-12): python, engine, archive or source, vendored versions, lxml/docx/docxtpl, soffice, folder connected/scratch, writable dirs, timezone, v3 leftovers (ENG-9 message), notice. Exit 0 / 10 when Word templates cannot be read.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    raise not_implemented("doctor")
