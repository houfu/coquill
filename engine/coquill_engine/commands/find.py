"""``find`` (admin mode). Owner: WP-D.

``find ["<request>"]``. Body (preferred): the user's request as plain text (``request: <text>`` line or free text), then ``!end``. Payload FindResult; state info. Exit 0 always (``match: none`` is not an error).

The body is free text, so it is read and decoded like any body (strict
UTF-8, size limit) but not parsed as ``set`` grammar: a final ``!end`` line
is dropped, a ``request:`` prefix is removed, lines are joined with spaces.
The argument is used only when the body is empty (DESIGN.md §15 item 7).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def request_text(text: str) -> str:
    lines = [ln.strip() for ln in text.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    if lines and lines[-1] == "!end":
        lines.pop()
    out = []
    for ln in lines:
        if ln.lower().startswith("request:"):
            ln = ln[len("request:") :].strip()
        if ln:
            out.append(ln)
    return " ".join(out)


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from pathlib import Path

    from coquill_engine.commands.setvals import require_paths
    from coquill_engine.job import setgrammar
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State
    from coquill_engine.template.find import find

    paths = require_paths(ctx)
    in_file = Path(args.in_file) if args.in_file else None
    raw, _transport = setgrammar.read_body(ctx.stdin, in_file, inbox=paths.inbox)
    request = request_text(setgrammar.decode(raw))
    setgrammar.consume_inbox_file(in_file, paths.inbox)
    if not request:
        request = (args.request or "").strip()
    from coquill_engine.commands.start import not_ready

    result = find(request, paths.template_search, limit=max(1, args.limit or 5))
    resp = Response(state=State.INFO, mode=Mode.ADMIN, command="find", payload=result)
    for c in result.candidates:  # GEN-5: offered only with a warning
        warn = not_ready(c.pack, c.status)
        if warn is not None:
            resp.findings.append(warn)
    return resp
