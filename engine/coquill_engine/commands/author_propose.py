"""``author propose`` (author mode). Owner: WP-H.

``author propose author/<pack> [--in FILE]``: no body -> code candidates (S2 code part); YAML body of rows -> recorded proposals (S2 model part).

As built: needs S0 and S1 done (StateConflict, exit 12, otherwise). No body:
``candidates.json``, ``proposal.json`` (one ``unknown`` row per candidate)
and ``proposal.md``; sources that are probably different forms stop with
SRC009 (``RefusedDocument``, exit 9; S2 marked blocked). With a body: the
model's rows, checked line by line (exit 4 when any line is rejected). The
response shows the first page of rows still awaiting a decision; the whole
table is in ``proposal.md``.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def stage_response(
    ws, command: str, stage: str, table, *, summary, lines, exit_code, turn, files
):
    """Shared by propose and decide: StageReport with a bounded table page."""
    from coquill_engine.authoring import proposal as prop
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema.authoring import ProposalTable, StageReport
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import Footer, State

    open_rows = [r for r in table.rows if r.decision is None or r.changed]
    shown = ProposalTable(rows=open_rows or table.rows, revision=table.revision)
    try:
        models = prop.load_models(ws)
        clauses = prop.clause_map(shown, models)
    except Exception:  # the table still renders without clause names
        clauses = None
    cells, page, pages = prop.table_rows(shown, clauses, page=1, escape=False)
    summary = list(summary)
    summary.append(prop.miss_rate_line(table))
    summary.append(
        f"{len(table.rows)} rows; {len(open_rows)} awaiting a decision; "
        f"showing page {page}/{pages} of "
        + ("those" if open_rows else "all rows")
        + "; the whole table is in proposal.md"
    )
    report = StageReport(
        stage=stage,
        status="open" if open_rows else "done",
        summary=summary,
        table=cells,
        open_questions=[f"{r.id}: {r.question}" for r in open_rows if r.question][:10],
        files=files,
    )
    return Response(
        state=State.AUTHORING,
        mode=Mode.AUTHOR,
        command=command,
        exit_code=exit_code,
        workspace=ws.id,
        lines=lines,
        payload=report,
        footer=Footer(
            next_turn=max(wsmod.next_turn(ws.record), (turn or 0) + 1),
            terminator="COQUILL_END",
        ),
    )


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import proposal as prop
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import ExitCode, RefusedDocument, UsageError
    from coquill_engine.schema._base import to_jsonable

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    turn = wsmod.body_turn(data)
    now = now_iso(ctx)
    with wsmod.open_workspace(
        ctx.paths, args.workspace, command="author propose"
    ) as ws:
        wsmod.require_ready(ws.record, "S2")
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        lines = []
        exit_code = ExitCode.OK
        if not data:
            try:
                cs, table = prop.build_candidates(ws)
            except RefusedDocument as err:
                wsmod.mark_stage(ws, "S2", "blocked", now=now)
                ws.record.stages["S2"].note = err.message
                wsmod.save(ctx.paths, ws)
                raise
            bases = {}
            for c in cs.candidates:
                bases[c.basis] = bases.get(c.basis, 0) + 1
            summary = [
                f"{len(cs.candidates)} candidates from {len(cs.sources)} source(s): "
                + ", ".join(f"{k} {bases[k]}" for k in sorted(bases))
            ]
            for rec in cs.alignment:
                summary.append(
                    f"{rec['source']} vs {rec['base']}: {rec['share']:.0%} of base "
                    f"paragraphs paired; {len(rec['groups'])} repeated group(s)"
                )
            summary.append("every row starts unknown; send the model's rows next")
            files = ["candidates.json", "proposal.json", "proposal.md"]
        else:
            if not isinstance(data, dict):
                from coquill_engine.errors import GrammarError

                raise GrammarError("the proposal body must be a mapping with rows:")
            table, lines = prop.record_proposals(ws, data, now=now)
            rejected = [ln for ln in lines if ln.status == "rejected"]
            if rejected:
                exit_code = ExitCode.PARTIAL
            summary = [
                f"{len(lines) - len(rejected)} proposal rows recorded, "
                f"{len(rejected)} rejected; nothing is decided until the author says so"
            ]
            files = ["proposal.json", "proposal.md"]
        wsmod.mark_stage(
            ws,
            "S2",
            "done",
            now=now,
            inputs_sha256=wsmod.sha256_json(to_jsonable(table)),
        )
        if turn is not None:
            wsmod.append_event(ws.record, "turn", at=now, turn=turn, body_sha256=sha)
        resp = stage_response(
            ws,
            "author propose",
            "S2",
            table,
            summary=summary,
            lines=lines,
            exit_code=int(exit_code),
            turn=turn,
            files=files,
        )
        if turn is not None:
            wsmod.record_turn(
                ws.record,
                turn,
                sha,
                first_seq=first_seq,
                last_seq=len(ws.record.events),
                response=to_jsonable(resp),
            )
        wsmod.save(ctx.paths, ws)
    return resp
