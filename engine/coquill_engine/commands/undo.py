"""``undo`` (interview mode). Owner: WP-D.

``undo <job> [--turn N]``: revert turn N (idempotent repeat) or the last applied turn (DESIGN.md §9.5).

A repeat of ``undo --turn N`` when turn N is already undone changes nothing
and answers ``replayed`` (exit 0). Turn N not the latest live turn, or
nothing to undo: StateConflict (exit 12). The response reports what changed
back and which branches opened or closed, then the usual index and asks.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import (
        compile_for_job,
        job_response,
        now_iso,
        record_template_change,
        require_paths,
        today_str,
    )
    from coquill_engine.job import apply, state, store

    paths = require_paths(ctx)
    now = now_iso(ctx)
    with store.open_job(paths, args.job, command="undo") as job:
        _pack, compiled, changed = compile_for_job(paths, job)
        rec = job.turns.get(str(args.turn)) if args.turn is not None else None
        repeat = rec is not None and rec.undone
        out = apply.undo_last_turn(job, compiled, turn=args.turn, now=now)
        if not repeat:
            record_template_change(job, changed, now=now)
        view = state.view(job, compiled, today=today_str(compiled))
        resp = job_response("undo", paths, job, view, out=out)
        resp.replayed = repeat
        if changed is not None:
            resp.findings.append(changed)
        if not repeat:
            store.save(paths, job)
    return resp
