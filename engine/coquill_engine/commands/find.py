"""``find`` (admin mode). Owner: WP-D.

``find ["<request>"]``. Body (preferred): the user's request as plain text (``request: <text>`` line or free text), then ``!end``. Payload FindResult; state info. Exit 0 always (``match: none`` is not an error).

The body is free text, so it is read and decoded like any body (strict
UTF-8, size limit) but not parsed as ``set`` grammar: a final ``!end`` line
is dropped, a ``request:`` prefix is removed, lines are joined with spaces.
The argument is used only when the body is empty (DESIGN.md §15 item 7);
given an argument, ``find`` reads standard input only if a body (or EOF) is
there within half a second, so it never waits on an idle one. ``match: none`` comes with
``confirm`` False and a ``checks: match fail`` line that says what to do: use
what the user handed over (``start <file>``, ``adapt <file>``), else stop.
Loose files in the project root are listed as ``file:`` lines whatever the
match (``template.takein.loose_files``, DESIGN.md §27).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

#: ``match: none`` is about the packs in ``templates/``. What the user handed
#: over in the conversation is not looked for there (DESIGN.md §27).
NO_MATCH = (
    "no template in templates/ matches this request. A template the user "
    "handed over (a file, or pasted text saved to a file): start <file>. An "
    "earlier document to reuse: adapt <file>. Neither: stop and tell the user "
    "(nothing to start)"
)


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

    from coquill_engine.commands.setvals import read_text, require_paths
    from coquill_engine.job import setgrammar
    from coquill_engine.schema.response import CheckResult
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State
    from coquill_engine.template.find import find

    paths = require_paths(ctx)
    in_file = Path(args.in_file) if args.in_file else None
    # with the request as an argument, a silent stdin is no body (half a
    # second); a body that starts arriving is read with the usual bound
    first = {"allow_silent": True, "first_wait": 0.5} if args.request else {}
    text, _transport = read_text(ctx, args.in_file, paths.inbox, **first)
    request = request_text(text)
    if not request:
        request = (args.request or "").strip()
    from coquill_engine.commands.start import not_ready

    result = find(request, paths.template_search, limit=max(1, args.limit or 5))
    from coquill_engine.schema.response import FindFile
    from coquill_engine.template.takein import loose_files

    result.files = [FindFile(name, kind) for name, kind in loose_files(paths)]
    resp = Response(state=State.INFO, mode=Mode.ADMIN, command="find", payload=result)
    for c in result.candidates:  # GEN-5: offered only with a warning
        warn = not_ready(c.pack, c.status)
        if warn is not None:
            resp.findings.append(warn)
    if result.match == "none":  # PRD §5.5 step 1: stop and say so
        resp.checks.append(
            CheckResult(
                name="match",
                status="fail",
                detail=NO_MATCH,
            )
        )
    setgrammar.consume_inbox_file(in_file, paths.inbox)
    return resp
