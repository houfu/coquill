"""``adopt`` (author mode). Owner: WP-K.

``adopt <pack> [--in F]``; body: the intake provenance YAML for the one
source. Lint, then a workspace at S5 (AUT-2). Mode author.

As built: the body is the ``author intake`` provenance body, keyed by the
template's file name::

    confirmed_by: <name>
    sources:
      <template file name>: {origin, licence, attribution, share_scope,
                             reuse: {basis, quote}}
    !end

An empty body is allowed (adoption proceeds; freeze will refuse until
provenance is given, which the response lists as open questions). The body
may carry ``turn: n`` (job rule). Exit 0; 9 lint errors, a pack v4 cannot
read (PCK003 names the v3 Markdown/HTML file) or a census refusal; 12 when
``author/<pack>`` already exists.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.commands.migrate import find_pack
    from coquill_engine.errors import ExitCode, GrammarError, StateConflict, UsageError
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import Footer, State
    from coquill_engine.upgrade.adopt import adopt, precheck

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    paths = ctx.paths
    from coquill_engine.commands.setvals import bounded_ctx

    ctx = bounded_ctx(ctx, getattr(args, "in_file", None))  # never waits without limit
    data, sha = wsmod.read_yaml_body(ctx, getattr(args, "in_file", None))
    if data is not None and not isinstance(data, dict):
        raise GrammarError(
            "the adopt body must be a YAML mapping (confirmed_by, sources)"
        )
    turn = wsmod.body_turn(data)
    pack_dir = find_pack(args.pack, ctx)
    wid = wsmod.workspace_id(pack_dir.name)
    now = now_iso(ctx)
    exists = (paths.authoring / pack_dir.name / wsmod.WORKSPACE_FILE).exists()
    if exists:
        if turn is not None:
            with wsmod.open_workspace(paths, wid, command="adopt") as ws:
                stored = wsmod.check_turn(ws.record, turn, sha)
                if stored is not None:
                    return wsmod.replay_response(stored)
        raise StateConflict(
            f"workspace {wid} already exists",
            hint=f"continue it (`author status {wid}`) or `purge {wid}` to start over",
        )
    # Lint and the layout check run before anything is written.
    checked = precheck(paths, pack_dir)
    ws = wsmod.create(paths, pack_dir.name, entry="S5", now=now)
    body = dict(data or {})
    body.pop("turn", None)
    with wsmod.lock_new(ws, command="adopt") as ws:
        first_seq = len(ws.record.events) + 1
        report = adopt(
            paths, pack_dir, provenance=body, now=now, ws=ws, checked=checked
        )
        from coquill_engine.authoring import intake as intake_mod

        found = intake_mod.findings(ws.record, intake_mod.load_census(ws))
        blocked = report.status == "blocked"
        if turn is not None:
            wsmod.append_event(ws.record, "turn", at=now, turn=turn, body_sha256=sha)
        resp = Response(
            state=State.AUTHORING,
            mode=Mode.AUTHOR,
            command="adopt",
            exit_code=int(ExitCode.TEMPLATE_INVALID if blocked else ExitCode.OK),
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
