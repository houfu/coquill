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
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.authoring import freeze as freeze_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_enrich import finish_turn, stage_response
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import GrammarError, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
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
        rec = freeze_mod.freeze(ws, by=by, version=args.pack_version, now=now)
        table = [["Row", "Branch", "Wording drafted by Claude and accepted"]]
        for row_id, wording in freeze_mod.model_wording_rows(ws):
            for branch in sorted(wording):
                table.append([row_id, branch, wording[branch]])
        summary = [
            f"{rec.pack} {rec.version} frozen: status ready, approved by "
            f"{rec.approved_by} on {rec.approved_on}",
            f"template sha256 {rec.template_sha256[:16]}…; written to "
            f"{rec.snapshot_dir} and {rec.pack_dir}",
            f"scrubbed: {', '.join(rec.scrubbed) or 'nothing'}",
            f"regression tests: {_cases(rec.tests, True)} generated from invented "
            f"values, {_cases(rec.tests, False)} of the author's kept",
            "leak check: no source value in any pack file",
        ]
        if rec.reported:
            summary.append("metadata to review: " + "; ".join(rec.reported[:5]))
        if rec.model_wording_rows:
            summary.append(
                "Gate 2: read again the wording Claude drafted "
                f"({', '.join(rec.model_wording_rows)}) in the table"
            )
        accepted = set(enrich_mod.accepted_defaults(ws))
        compiled_defaults = _proposed_defaults(ws, accepted)
        if compiled_defaults:
            summary.append(
                "defaults still proposed by Claude (not accepted): "
                + ", ".join(compiled_defaults)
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


def _proposed_defaults(ws, accepted: set[str]) -> list[str]:
    from coquill_engine.template.overlay import parse_overlay

    path = ws.paths.templates / ws.record.pack / "coquill.yaml"
    overlay, _ = parse_overlay(path.read_text(encoding="utf-8"))
    out = []
    for name, f in overlay.fields.items():
        if f.default is not None and name not in accepted:
            out.append(name)
        for attr, g in f.fields.items():
            if g.default is not None and f"{name}.{attr}" not in accepted:
                out.append(f"{name}.{attr}")
    return out


def _cases(files: list[str], generated: bool) -> int:
    from coquill_engine.authoring.freeze import GENERATED

    return sum(
        1
        for f in files
        if ".answers." in f and f.startswith(f"tests/{GENERATED}") == generated
    )
