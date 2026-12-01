"""``author intake`` (author mode). Owner: WP-G.

``author intake <pack> --source FILE... --base FILE``; body YAML provenance per source (origin, licence, attribution, share_scope, reuse {basis, quote}) then ``!end``. S0.

As built: creates ``authoring/<pack>/`` or re-runs S0 on an existing
workspace (same files only). The body may carry ``turn: n`` (job rule:
same turn and body replays the stored response; another body is
TurnConflict). Exit 0; 9 when the census refuses a source (the response is
the located report: ``findings`` SRC001/002/003/008, stage ``blocked``);
6 for a missing file; 12 when the workspace holds other sources.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def now_iso(ctx: RunContext) -> str:
    import datetime as dt

    return (
        ctx.now.astimezone(dt.timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _resolve(ctx: RunContext, name: str) -> Path:
    p = Path(name).expanduser()
    if p.is_absolute() or p.exists() or ctx.paths is None:
        return p
    q = ctx.paths.root / p
    return q if q.exists() else p


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import intake as intake_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import ExitCode, UsageError
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import Footer, State

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    paths = ctx.paths
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    if data is not None and not isinstance(data, dict):
        from coquill_engine.errors import GrammarError

        raise GrammarError(
            "the intake body must be a YAML mapping (confirmed_by, sources)"
        )
    turn = wsmod.body_turn(data)
    wid = wsmod.workspace_id(args.pack)
    now = now_iso(ctx)
    sources = [_resolve(ctx, s) for s in args.source]
    base = _resolve(ctx, args.base)
    folder = paths.authoring / args.pack
    if (folder / wsmod.WORKSPACE_FILE).exists():
        cm = wsmod.open_workspace(paths, wid, command="author intake")
    else:
        cm = wsmod.lock_new(
            wsmod.create(paths, args.pack, entry="S0", now=now),
            command="author intake",
        )
    with cm as ws:
        if turn is not None:
            stored = wsmod.check_turn(ws.record, turn, sha)
            if stored is not None:
                return wsmod.replay_response(stored)
        first_seq = len(ws.record.events) + 1
        report = intake_mod.intake(
            ws, sources, base=str(base), provenance=data or {}, now=now
        )
        found = intake_mod.findings(ws.record, intake_mod.load_census(ws))
        exit_code = (
            ExitCode.TEMPLATE_INVALID if report.status == "blocked" else ExitCode.OK
        )
        if turn is not None:
            wsmod.append_event(ws.record, "turn", at=now, turn=turn, body_sha256=sha)
        resp = Response(
            state=State.AUTHORING,
            mode=Mode.AUTHOR,
            command="author intake",
            exit_code=int(exit_code),
            workspace=wid,
            findings=found,
            payload=report,
            footer=Footer(
                next_turn=max(wsmod.next_turn(ws.record), (turn or 0) + 1),
                terminator="COQUILL_END",
            ),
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
        wsmod.save(paths, ws)
    return resp
