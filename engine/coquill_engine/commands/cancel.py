"""``cancel`` (interview mode). Owner: WP-D.

``cancel <job>``: status cancelled; record kept. Exit 0 / 12 if done.

Cancelling sets ``cancelled`` (terminal: only ``purge`` and ``status`` act on
it), appends a ``cancel`` event, writes ``record.md``/``record.json`` through
``render.record.write_record`` and saves. Values are kept. A retried cancel of
a cancelled job changes nothing and answers ``replayed``. Rule findings that
were open at the time are copied into ``job.warnings`` so the record shows
them.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def _done(paths, job, command: str, *, replayed: bool, files) -> Response:
    from coquill_engine.commands.setvals import deliver_for
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import OutputInfo, State

    resp = Response(
        state=State.CANCELLED,
        mode=Mode.INTERVIEW,
        command=command,
        job=job.job_id,
        replayed=replayed,
    )
    for kind, path in files:
        resp.outputs.append(OutputInfo(kind=kind, path=path))
    resp.deliver = deliver_for(paths, job, State.CANCELLED)
    return resp


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import (
        compile_for_job,
        now_iso,
        record_template_change,
        require_paths,
        today_str,
    )
    from coquill_engine.errors import StateConflict
    from coquill_engine.job import events, state, store
    from coquill_engine.paths import job_dir
    from coquill_engine.schema.job import JobStatus

    paths = require_paths(ctx)
    folder = job_dir(paths, args.job)
    with store.open_job(paths, args.job, command="cancel") as job:
        if job.status is JobStatus.CANCELLED:
            files = [("record", _rel(paths, folder / "record.md"))]
            return _done(paths, job, "cancel", replayed=True, files=files)
        if job.status is JobStatus.DONE:
            raise StateConflict(
                f"job {job.job_id} is done; its documents were made",
                hint=f"to change it, reopen {job.job_id}; to delete it, purge it",
            )
        now = now_iso(ctx)
        _pack, compiled, changed = compile_for_job(paths, job)
        record_template_change(job, changed, now=now)
        view = state.view(job, compiled, today=today_str(compiled))
        for f in view.rules:
            if not any(
                w.code == f.code and w.subject == f.subject for w in job.warnings
            ):
                job.warnings.append(f)
        before = job.status.value
        job.status = JobStatus.CANCELLED
        events.append(job, "cancel", at=now, status_before=before)
        job.updated_at = now
        written = render_record(paths, job, compiled, folder)
        store.save(paths, job)
    return _done(paths, job, "cancel", replayed=False, files=written)


def _rel(paths, path) -> str:
    """Paths in ``outputs:`` are relative to the project root, as ``finish``
    prints them."""
    from pathlib import Path

    try:
        return Path(path).resolve().relative_to(paths.root.resolve()).as_posix()
    except ValueError:
        return str(path)


def render_record(paths, job, compiled, folder):
    """Write the record (markdown and JSON); list the markdown as ``record``."""
    from coquill_engine.render.record import write_record

    md = write_record(job, compiled, folder)[0]
    return [("record", _rel(paths, md))]
