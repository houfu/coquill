"""JSON-mode formatter (ENG-13). Owner: WP-D0. Stdlib only.

Envelope: ``{"coquill": "coquill.response/1", "engine": ENGINE_VERSION,
**to_jsonable(response)}``. Not budgeted and not paged except the review
table (same pages as text). Schema snapshot tests live in
tests/unit/protocol/test_json_schema.py.
"""

from __future__ import annotations

import json

from coquill_engine import ENGINE_VERSION, RESPONSE_SCHEMA
from coquill_engine.schema._base import to_jsonable
from coquill_engine.schema.response import Response


def format_json(resp: Response) -> str:
    body = {"coquill": RESPONSE_SCHEMA, "engine": ENGINE_VERSION}
    body.update(to_jsonable(resp))
    return json.dumps(body, ensure_ascii=False, indent=1) + "\n"
