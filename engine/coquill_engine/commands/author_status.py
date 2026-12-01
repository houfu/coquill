"""``author status`` (author mode). Owner: WP-G.

``author status [author/<pack>]``: stages, next action, stale stages.

As built: with a workspace, the payload is a StageReport whose ``stage`` is
the next stage to run (S7 when all are done), ``summary`` names the stage
reached and the next command, and ``table`` lists every stage with its status.
Without one, the table lists every workspace with its next stage. Reads only
(no lock, nothing written). Exit 0; 6 when the workspace does not exist.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import UsageError
    from coquill_engine.schema.authoring import STAGES, StageReport
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    target = getattr(args, "workspace", None)
    if not target:
        rows = [["workspace", "stage reached", "next", "updated"]]
        for rec in wsmod.list_workspaces(ctx.paths):
            nxt = wsmod.next_stage(rec)
            st = rec.stages.get(nxt) if nxt else None
            rows.append(
                [
                    rec.workspace,
                    wsmod.stage_reached(rec) or "none",
                    f"{nxt} ({st.status if st else 'pending'})" if nxt else "done",
                    rec.updated_at,
                ]
            )
        report = StageReport(
            stage="-",
            status="list",
            summary=[f"{len(rows) - 1} workspace(s)"],
            table=rows if len(rows) > 1 else [],
        )
        return Response(
            state=State.AUTHORING,
            mode=Mode.AUTHOR,
            command="author status",
            payload=report,
        )
    record = wsmod.load(ctx.paths, target)
    nxt = wsmod.next_stage(record)
    reached = wsmod.stage_reached(record)
    table = [["stage", "name", "status", "at", "note"]]
    for s in STAGES:
        st = record.stages.get(s)
        table.append(
            [
                s,
                wsmod.STAGE_NAMES[s],
                st.status if st else "pending",
                (st.at if st else None) or "",
                (st.note if st else None) or "",
            ]
        )
    stale = [
        s for s in STAGES if record.stages.get(s) and record.stages[s].status == "stale"
    ]
    summary = [
        "stage reached: "
        + (f"{reached} {wsmod.STAGE_NAMES[reached]}" if reached else "none"),
        "next: " + wsmod.next_action(record),
    ]
    if stale:
        summary.append("stale (re-run in order): " + ", ".join(stale))
    summary.append(
        "sources: "
        + ", ".join(
            f"{s.source_id} {s.original_name} ({s.role}, {s.kind}"
            + (", refused" if s.refused else "")
            + (", reuse confirmed" if s.reuse else ", reuse not confirmed")
            + ")"
            for s in record.sources
        )
        if record.sources
        else "sources: none"
    )
    st = record.stages.get(nxt) if nxt else None
    report = StageReport(
        stage=nxt or "S7",
        status=(st.status if st else "pending") if nxt else "done",
        summary=summary,
        table=table,
        files=["workspace.json"],
    )
    return Response(
        state=State.AUTHORING,
        mode=Mode.AUTHOR,
        command="author status",
        workspace=target,
        payload=report,
    )
