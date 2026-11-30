"""``author decide`` (author mode). Owner: WP-H.

``author decide author/<pack> [--check]``: YAML body of decisions (one per row id) -> S3; --check runs Gate 1 (exit 13 when it cannot pass).

As built: needs S0-S2 done. The body is ``by: <name>`` plus ``decisions:``
mapping each row id to ``accept`` / ``reject`` / a mapping (``action``,
``name``, ``class``, ``type``, ``wording``, ``wording_origin``, ``answers``);
a key that is not an existing row id (``all``, ``*``, a range) rejects that
line (exit 4). ``add:`` is a list of rows the author adds (the rows the
model missed): ``where: {paragraph: <id>, span: [s, e]}`` (no span: the whole
paragraph), ``text:`` the selected words (checked against the extract),
``class``, ``name`` and what that class needs (``type``, ``wording``,
``wording_origin``, ``answers``, ``linked_to``). Each is recorded
``proposed_by: author``, decided as accepted, and counted in the summary's
``author-added rows`` line (the miss rate). ``--check`` runs Gate 1 after any body: on pass ``plan.json``
is written and S3 marked done; otherwise the response is ``state: error``,
``E_GATE1``, exit 13, with one ``gaps:`` line per failing row (decisions in
the body are still recorded). A decision recorded after Gate 1 passed, or a
failed re-check, withdraws the plan: S3 goes back to pending (later stages
stale) and ``plan.json`` is removed.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

MAX_GAP_LINES = 25


def withdraw_plan(ws, now: str, why: str) -> bool:
    """A decision after Gate 1 passed, or a failed re-check, withdraws the
    plan: S3 back to pending (later stages go stale) and plan.json removed,
    so nothing downstream applies a plan the author has since changed."""
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.authoring.proposal import ws_dir

    st = ws.record.stages.get("S3")
    plan = ws_dir(ws) / "plan.json"
    withdrawn = False
    if st is not None and st.status == "done":
        wsmod.mark_stage(ws, "S3", "pending", now=now)
        ws.record.stages["S3"].note = why
        withdrawn = True
    if plan.exists():
        plan.unlink()
        withdrawn = True
    return withdrawn


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import proposal as prop
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.commands.author_propose import stage_response
    from coquill_engine.errors import ExitCode, GrammarError, UsageError
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.schema.response import ErrorInfo, State

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    if data is not None and not isinstance(data, dict):
        raise GrammarError("the decision body must be a mapping (by, decisions)")
    turn = wsmod.body_turn(data)
    now = now_iso(ctx)
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author decide") as ws:
        wsmod.require_ready(ws.record, "S3")
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        lines = []
        exit_code = ExitCode.OK
        summary = []
        files = ["proposal.json", "proposal.md"]
        if data:
            table, lines = prop.record_decisions(
                ws, data, by=data.get("by", ""), now=now
            )
            rejected = [ln for ln in lines if ln.status == "rejected"]
            if rejected:
                exit_code = ExitCode.PARTIAL
            if len(rejected) < len(lines) and withdraw_plan(
                ws, now, "decisions changed after Gate 1"
            ):
                summary.append("decisions changed: Gate 1 must be run again")
            summary.append(
                f"{len(lines) - len(rejected)} decisions recorded, {len(rejected)} rejected"
            )
        else:
            table = prop.load_table(ws)
        error = None
        if getattr(args, "check", False):
            passed, gaps = prop.gate1(ws)
            if passed:
                wsmod.mark_stage(
                    ws,
                    "S3",
                    "done",
                    now=now,
                    inputs_sha256=wsmod.sha256_json(to_jsonable(table)),
                )
                files.append("plan.json")
                summary.append("Gate 1 passed: plan.json written")
                for f in prop.name_findings(table):
                    summary.append(f"{f.code}: {f.message}")
            else:
                withdraw_plan(ws, now, "Gate 1 failed")
                exit_code = ExitCode.GATE_BLOCKED
                shown = gaps[:MAX_GAP_LINES]
                if len(gaps) > len(shown):
                    shown.append(
                        {"field": "…", "reason": f"+{len(gaps) - len(shown)} more"}
                    )
                error = ErrorInfo(
                    code="E_GATE1",
                    message=f"Gate 1 cannot pass: {len({g['field'] for g in gaps})} "
                    "row(s) need the author",
                    hint="decide each listed row, then run `author decide --check` again",
                    details={"gaps": shown},
                )
        if turn is not None:
            wsmod.append_event(ws.record, "turn", at=now, turn=turn, body_sha256=sha)
        resp = stage_response(
            ws,
            "author decide",
            "S3",
            table,
            summary=summary,
            lines=lines,
            exit_code=int(exit_code),
            turn=turn,
            files=files,
        )
        if error is not None:
            resp.state = State.ERROR
            resp.error = error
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
