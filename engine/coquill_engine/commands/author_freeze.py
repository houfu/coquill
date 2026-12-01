"""``author freeze`` (author mode). Owner: WP-J.

``author freeze author/<pack> --version X.Y.Z``; body ``by: <name>`` then ``!end``. Gate 2 (S7).

As built: exit 13 (``E_FREEZE``) when provenance, the round trip, the
scrub or the leak check stops the freeze (nothing is written to the pack);
on success the payload's table shows again every option wording the model
drafted and the author accepted (Gate 2), and the summary offers
``purge author/<pack>``.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import freeze as freeze_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_enrich import finish_turn, stage_response
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import GrammarError, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    if data is not None and not isinstance(data, dict):
        raise GrammarError("the freeze body is `by: <name>`")
    turn = wsmod.body_turn(data)
    by = (data or {}).get("by")
    now = now_iso(ctx)
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author freeze") as ws:
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        rec = freeze_mod.freeze(
            ws,
            by=by,
            version=args.pack_version,
            now=now,
            leak_ack=(data or {}).get("leak_ack"),
        )
        table = [["Row or overlay path", "Branch", "Added wording", "Origin"]]
        for row_id, wording in freeze_mod.model_wording_rows(ws):
            for branch in sorted(wording):
                table.append([row_id, branch, wording[branch], "model_accepted"])
        for path, text, origin in freeze_mod.printed_wording(ws):
            table.append([path, "", text, origin])
        summary = [
            f"{rec.pack} {rec.version} frozen: status ready, approved by "
            f"{rec.approved_by} on {rec.approved_on}",
            f"template sha256 {rec.template_sha256[:16]}…; written to "
            f"{rec.snapshot_dir} and {rec.pack_dir}",
            f"scrubbed: {', '.join(rec.scrubbed) or 'nothing'}",
            f"regression tests: {_cases(rec.tests, True)} generated from invented "
            f"values, {_cases(rec.tests, False)} of the author's kept",
            next(
                (r for r in rec.reported if r.startswith("leak check:")),
                "leak check: not recorded",
            ),
        ]
        for lk in rec.leak_check:
            summary.append(f"Gate 2: leak finding overruled: {lk.file}: {lk.value}")
        other = [r for r in rec.reported if not r.startswith("leak check:")]
        if other:
            summary.append("metadata to review: " + "; ".join(other[:5]))
        if rec.model_wording_rows:
            summary.append(
                "Gate 2: read again the wording Claude drafted "
                f"({', '.join(rec.model_wording_rows)}) in the table"
            )
        summary.append(
            f"the workspace holds client documents: `purge {ws.id}` when done"
        )
        report = StageReport(
            stage="S7",
            status="done",
            summary=summary,
            table=table if len(table) > 1 else [],
            files=[freeze_mod.FREEZE_FILE, rec.snapshot_dir, rec.pack_dir],
        )
        resp = stage_response("author freeze", ws.id, report)
        finish_turn(ws, turn, sha, first_seq, resp, now)
        wsmod.save(ctx.paths, ws)
    return resp


def _cases(files: list[str], generated: bool) -> int:
    from coquill_engine.authoring.freeze import GENERATED

    return sum(
        1
        for f in files
        if ".answers." in f and f.startswith(f"tests/{GENERATED}") == generated
    )
