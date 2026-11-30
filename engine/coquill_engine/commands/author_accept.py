"""``author accept`` (author mode). Owner: WP-I.

``author accept author/<pack> [--redline F]``: CoQuill's accept of its own changes, then verify.

As built: accepts only CoQuill-authored changes from ``build/redline.docx``
(or ``--redline F``, e.g. a copy the author reviewed in Word), strips the
comments, writes ``build/template.docx`` and runs the invariant check against
the base. Other authors' changes left in the file: StateConflict (exit 12),
nothing written. A failed check: S4 blocked, exit 13. A pass marks S4 done.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import invariant, redline
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands import author_tag as at
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import InvariantFailed, StateConflict, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    now = now_iso(ctx)
    failure = None
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author accept") as ws:
        wsmod.require_ready(ws.record, "S4")
        plan = at.load_plan(ws)
        base = at.base_path(ws, plan)
        source = (
            Path(args.redline)
            if getattr(args, "redline", None)
            else ws.dir / at.REDLINE
        )
        if getattr(args, "redline", None) and not source.is_absolute():
            source = Path(ctx.paths.root) / source
        if not source.exists():
            raise StateConflict(
                f"no redline at {source}", hint=f"run `author redline {ws.id}`"
            )
        out = ws.dir / at.TEMPLATE
        tmp = out.with_name(out.name + ".partial")
        redline.accept(source, tmp, plan)
        report = invariant.check(base, tmp, plan)
        files = [at.write_report(ws, report)]
        if report.result == "PASS":
            tmp.replace(out)
            files.insert(0, at.TEMPLATE)
            wsmod.mark_stage(
                ws.record,
                "S4",
                "done",
                now=now,
                inputs_sha256=at.inputs_hash(plan, base, out),
            )
            status = "done"
            summary = [
                "accepted CoQuill's changes; comments removed",
                *at.report_lines(report),
                f"next: `author enrich {ws.id}`",
            ]
        else:
            tmp.unlink()
            wsmod.mark_stage(ws.record, "S4", "blocked", now=now)
            ws.record.stages["S4"].note = "accepted redline fails the invariant check"
            status = "blocked"
            summary = at.report_lines(report)
            failure = InvariantFailed(
                "the accepted redline fails the invariant check",
                details={
                    "failed": [c.name for c in report.checks if c.status == "FAIL"],
                    "missing": report.missing,
                    "unplanned": report.unplanned[:10],
                },
            )
        stage_report = StageReport(
            stage="S4",
            status=status,
            summary=summary,
            table=at.check_table(report),
            files=files,
        )
        wsmod.save(ctx.paths, ws)
    if failure is not None:
        raise failure
    return at.response("author accept", args.workspace, stage_report)
