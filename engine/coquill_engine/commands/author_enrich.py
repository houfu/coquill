"""``author enrich`` (author mode). Owner: WP-J.

``author enrich author/<pack> [--in FILE]``: YAML overlay draft body -> compile, lint, question table (S5).

As built: needs S0-S4 done. Body: the overlay mapping (``coquill: 3`` ...),
or ``{overlay: ..., accept_defaults: [names], by: name}``; ``turn: n`` as
every authoring body. Exit 9 (``E_LINT``, state error) when the draft or the
compiled template has lint errors; the question table is shown either way.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine import yamlio
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import ExitCode, LintErrors, UsageError

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    turn = wsmod.body_turn(data)
    overlay, accept, by, origins = enrich_mod.split_body(data)
    text = yamlio.dump(overlay) if overlay is not None else None
    now = now_iso(ctx)
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author enrich") as ws:
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        report = enrich_mod.enrich(
            ws, text, now=now, accept_defaults=accept, by=by, wording_origins=origins
        )
        resp = stage_response("author enrich", ws.id, report)
        if report.status == "blocked":
            set_error(
                resp,
                LintErrors(
                    "S5 is blocked: lint errors, or overlay text that prints without a recorded origin",
                    hint=f"see {enrich_mod.LINT}; fix the draft and send it again",
                ),
                ExitCode.TEMPLATE_INVALID,
            )
        finish_turn(ws, turn, sha, first_seq, resp, now)
        wsmod.save(ctx.paths, ws)
    return resp


def stage_response(command: str, ws_id: str, report) -> Response:
    """Shared by enrich, prove and freeze."""
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State

    return Response(
        state=State.AUTHORING,
        mode=Mode.AUTHOR,
        command=command,
        workspace=ws_id,
        payload=report,
    )


def set_error(resp: Response, err, exit_code) -> None:
    from coquill_engine.schema.response import ErrorInfo, State

    resp.state = State.ERROR
    resp.exit_code = int(exit_code)
    resp.error = ErrorInfo(
        code=err.code, message=err.message, hint=err.hint, details=dict(err.details)
    )


def finish_turn(ws, turn, sha, first_seq, resp, now) -> None:
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema._base import to_jsonable

    if turn is None:
        return
    wsmod.append_event(ws.record, "turn", at=now, turn=turn, body_sha256=sha)
    wsmod.record_turn(
        ws.record,
        turn,
        sha,
        first_seq=first_seq,
        last_seq=len(ws.record.events),
        response=to_jsonable(resp),
    )
