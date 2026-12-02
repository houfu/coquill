"""``reopen`` (interview mode). Owner: WP-D.

``reopen <job>``: done -> collecting, version + 1; earlier outputs untouched.

Every value is kept, so a reopened job whose answers are still complete goes
straight to ``review`` (``apply.settle`` decides, as after any turn) and the
response carries the table; the next ``finish`` writes ``_v<n>`` outputs.
The sign-off of the earlier version stays in the event log but is cleared
from ``job.signoff``: it approved the earlier output, not the next one.
Not done: StateConflict (exit 12).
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
    from coquill_engine.errors import StateConflict
    from coquill_engine.job import apply, events, state, store
    from coquill_engine.render.context import today_for
    from coquill_engine.schema.job import JobStatus

    paths = require_paths(ctx)
    now = now_iso(ctx)
    with store.open_job(paths, args.job, command="reopen") as job:
        if job.status is not JobStatus.DONE:
            hint = None
            if job.status is JobStatus.CANCELLED:
                hint = "a cancelled job cannot be reopened; start a new one"
            raise StateConflict(
                f"job {job.job_id} is {job.status.value}, not done; nothing to reopen",
                hint=hint,
            )
        _pack, compiled, changed = compile_for_job(paths, job)
        job.version += 1
        job.status = JobStatus.COLLECTING
        job.signoff = None
        events.append(job, "reopen", at=now, version=job.version)
        record_template_change(job, changed, now=now)
        apply.settle(job, compiled, now=now, turn=None, today=today_for(compiled))
        job.updated_at = now
        view = state.view(job, compiled, today=today_str(compiled))
        resp = job_response("reopen", paths, job, view)
        if changed is not None:
            resp.findings.append(changed)
        store.save(paths, job)
    return resp
