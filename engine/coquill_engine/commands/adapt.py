"""``adapt`` (interview mode; DESIGN.md §27).

``adapt <source> [--in F]``; body: YAML naming exact text of ``source`` and
what becomes of it (``replace``, ``remove``, ``optional``, ``insert``; see
``authoring.adapt``), then ``!end``. Makes a one-off draft pack from an
earlier document that the user handed over, for ``start`` to fill in. Exit 0;
5 when an entry cannot be placed (each is a ``rejected:`` line; nothing is
written) or the body is not the expected YAML; 6 no such file; 9 the result
does not compile, or the file is in a format v4 does not read; 13 the tagger
refused or the proof that the copy equals the document failed.

Not authoring: there is no workspace, no gate and no approval. The pack goes
to ``<root>/.coquill/packs/``, is ``draft`` and has ``review: required``, so
its outputs carry ``_DRAFT`` until someone signs them off.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

USAGE = (
    "body: YAML with replace: [{find: <exact text>, field: <name>}], and as "
    "needed remove: [<exact text>], optional: [{find:, field:}], insert: "
    "[{after: <exact text>, field:}]; then a line !end"
)


def shown_path(path, root) -> str:
    """``path`` relative to the project root when it is inside it."""
    from pathlib import Path

    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import adapt as A
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.setvals import bounded_ctx, require_paths
    from coquill_engine.errors import ExitCode, FileMissing, GrammarError
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import AdaptReport, LineResult, State
    from coquill_engine.template import takein

    paths = require_paths(ctx)
    source = takein.handed_file(args.source, paths)
    if source is None:
        raise FileMissing(
            f"no file at {args.source}",
            hint="give the path of the earlier document (.docx, .md or .txt); "
            "save pasted text to a file first",
            details={"path": args.source},
        )
    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    if data is None:
        raise GrammarError("adapt needs a body saying what to change", hint=USAGE)
    if not isinstance(data, dict):
        raise GrammarError("the adapt body must be a YAML mapping", hint=USAGE)
    try:
        made = A.build(
            source, data, body_sha256=sha, packs_root=takein.packs_root(paths)
        )
    except A.Refused as exc:
        return Response(
            state=State.ERROR,
            mode=Mode.INTERVIEW,
            command="adapt",
            exit_code=int(ExitCode.INPUT_REFUSED),
            lines=[
                LineResult(
                    lineno=p.lineno,
                    path=p.where,
                    status="rejected",
                    reason=p.reason,
                    suggestions=p.suggestions,
                )
                for p in exc.problems
            ],
        )
    resp = Response(
        state=State.INFO,
        mode=Mode.INTERVIEW,
        command="adapt",
        payload=AdaptReport(
            source=source.name,
            template=shown_path(made.template, paths.root),
            fields=made.fields,
            changes=made.changes,
        ),
    )
    from coquill_engine.commands.start import not_ready

    warn = not_ready(made.name, "draft")
    if warn is not None:
        resp.findings.append(warn)
    return resp
