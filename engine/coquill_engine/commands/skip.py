"""``skip`` (interview mode). Owner: WP-D.

``skip <job> <field>``: same as ``!skip``; optional fields only (else 12 with reason).

The field may be a scalar or an item path (``milestones[2].note``). It is
applied as a one-line body with no turn number (so it never takes a number
the interviewer counts with); an unknown field is FieldNotFound (exit 6)
with suggestions, any other refusal (required, hidden, done job) is
StateConflict (exit 12) with the reason, and nothing is written.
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
    from coquill_engine.errors import FieldNotFound, StateConflict, UsageError
    from coquill_engine.job import apply, setgrammar, state, store
    from coquill_engine.schema.job import SourceKind, ValueSource
    from coquill_engine.schema.setinput import SetBody, SetLine

    paths = require_paths(ctx)
    path, why = setgrammar.parse_path(args.field)
    if path is None:
        raise UsageError(f"not a field: {args.field!r} ({why})")
    now = now_iso(ctx)
    with store.open_job(paths, args.job, command="skip") as job:
        _pack, compiled, changed = compile_for_job(paths, job)
        if path.field not in compiled.fields:
            import difflib

            sugg = difflib.get_close_matches(path.field, list(compiled.fields), n=3)
            raise FieldNotFound(
                f"{job.job_id} has no field {path.field}",
                hint=("did you mean " + ", ".join(sugg) + "?") if sugg else None,
                details={"suggestions": sugg},
            )
        line = SetLine(
            1, "skip", path, None, ValueSource(SourceKind.USER), f"!skip {args.field}"
        )
        body = SetBody(turn=None, lines=[line], body_sha256="", transport="argv")
        today = today_str(compiled)
        out = apply.apply_body(job, compiled, body, now=now, today=today)
        rejected = [r for r in out.lines if r.status == "rejected"]
        if rejected:
            raise StateConflict(
                f"{args.field} cannot be skipped: {rejected[0].reason}",
                hint="use !pending in a set body if the user does not know yet",
            )
        record_template_change(job, changed, now=now)
        view = state.view(job, compiled, today=today)
        resp = job_response("skip", paths, job, view, out=out)
        if changed is not None:
            resp.findings.append(changed)
        store.save(paths, job)
    return resp
