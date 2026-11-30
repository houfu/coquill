"""``author verify`` (author mode). Owner: WP-I.

``author verify author/<pack>``: re-run the invariant check on build/template.docx.

As built: writes ``build/invariant.json``; a FAIL marks S4 blocked and exits
13 (InvariantFailed). A PASS leaves the stages as they were.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import invariant
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands import author_tag as at
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import InvariantFailed, StateConflict, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    now = now_iso(ctx)
    failure = None
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author verify") as ws:
        plan = at.load_plan(ws)
        base = at.base_path(ws, plan)
        template = ws.dir / at.TEMPLATE
        if not template.exists():
            raise StateConflict(
                "no build/template.docx yet", hint=f"run `author tag {ws.id}`"
            )
        report = invariant.check(base, template, plan)
        files = [at.write_report(ws, report)]
        status = "done" if report.result == "PASS" else "blocked"
        if report.result != "PASS":
            wsmod.mark_stage(ws.record, "S4", "blocked", now=now)
            ws.record.stages["S4"].note = "invariant check failed"
            failure = InvariantFailed(
                "build/template.docx fails the invariant check",
                details={
                    "failed": [c.name for c in report.checks if c.status == "FAIL"],
                    "missing": report.missing,
                    "unplanned": report.unplanned[:10],
                },
            )
        stage_report = StageReport(
            stage="S4",
            status=status,
            summary=at.report_lines(report),
            table=at.check_table(report),
            files=files,
        )
        wsmod.save(ctx.paths, ws)
    if failure is not None:
        raise failure
    return at.response("author verify", args.workspace, stage_report)
