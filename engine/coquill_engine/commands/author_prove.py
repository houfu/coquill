"""``author prove`` (author mode). Owner: WP-J.

``author prove author/<pack> [--in FILE]``: YAML body mapping source_id -> answers; S6 report.

As built: needs S0-S5 done. Exit 13 (``E_GATE``, state error) when any
deviation is UNEXPECTED (S6 blocked); exit 3 when an answer set has gaps.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import prove as prove_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_enrich import (
        finish_turn,
        set_error,
        stage_response,
    )
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import ExitCode, GateBlocked, UsageError

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    turn = wsmod.body_turn(data)
    now = now_iso(ctx)
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author prove") as ws:
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        _report, stage = prove_mod.prove(ws, data or {}, now=now)
        resp = stage_response("author prove", ws.id, stage)
        if stage.status == "blocked":
            set_error(
                resp,
                GateBlocked(
                    "the round trip found unexpected deviations",
                    hint=f"see {prove_mod.ROUNDTRIP}; fix the plan, template or "
                    "answers and prove again",
                ),
                ExitCode.GATE_BLOCKED,
            )
        finish_turn(ws, turn, sha, first_seq, resp, now)
        wsmod.save(ctx.paths, ws)
    return resp
