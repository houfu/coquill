"""``author redline`` (author mode). Owner: WP-I.

``author redline author/<pack>``: write build/redline.docx (AUT-13).

As built: the plan as tracked changes authored "CoQuill" with one comment
per plan row (no source values in comments), checked in redline form by the
invariant check before it is reported. Stages are not changed: the redline
is for the author to read in Word; ``author accept`` turns it into the
template. Whether Word opens it without repair is product check 10.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import invariant, redline
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands import author_tag as at
    from coquill_engine.errors import InvariantFailed, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    with wsmod.open_workspace(
        ctx.paths, args.workspace, command="author redline"
    ) as ws:
        wsmod.require_ready(ws.record, "S4")
        at.verify_gate1(ws)
        plan = at.load_plan(ws)
        base = at.base_path(ws, plan)
        out = ws.dir / at.REDLINE
        out.parent.mkdir(parents=True, exist_ok=True)
        redline.make_redline(base, plan, out)
        report = invariant.check(base, out, plan)
        if report.result != "PASS":
            out.unlink()
            raise InvariantFailed(
                "the redline fails the invariant check (a bug: it is made from the plan)",
                details={
                    "failed": [c.name for c in report.checks if c.status == "FAIL"]
                },
            )
        rows = sorted({e.row_id for e in plan.entries})
        stage_report = StageReport(
            stage="S4",
            status="redline",
            summary=[
                f"redline: {len(plan.entries)} change(s) for {len(rows)} plan row(s), "
                "authored CoQuill, one comment per row",
                f"open {at.REDLINE} in Word to read it; then `author accept {ws.id}`",
            ],
            table=at.check_table(report),
            files=[at.REDLINE],
        )
    return at.response("author redline", args.workspace, stage_report)
