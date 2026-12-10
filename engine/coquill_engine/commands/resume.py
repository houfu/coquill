"""``resume`` (interview mode). Owner: WP-D.

``resume <job-file> [--template PATH]``: import an attached job file (no-folder case, GEN-14) and print the resume card.

Steps: ``store.import_job_file`` copies the file into ``output/<job_id>/``
(refusing a different job of the same id, a shorter or diverged log). Then,
under the lock, the job is bound to the template: ``--template`` when given,
else the usual resolution (DESIGN.md §9.9); ``pack_dir`` is rewritten to the
template found, so the next ``set`` in this folder needs no ``--template``.
A ``resumed`` event records the import; a template whose hash differs from
the job's adds ``status_warning`` and OVL005. The response is the resume card.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import (
        compile_for_job,
        copy_notice,
        now_iso,
        record_template_change,
        require_paths,
        today_str,
    )
    from coquill_engine.commands.status import resume_card
    from coquill_engine.job import events, state, store

    paths = require_paths(ctx)
    imported = store.import_job_file(paths, Path(args.job_file))
    override = None
    if args.template:
        # a handed-over file is taken in exactly as at start (DESIGN.md §27),
        # so the same file gives the same private pack and the same hash
        from coquill_engine.template.takein import handed_file, resolve_template

        if handed_file(args.template, paths) is not None:
            override = resolve_template(args.template, paths).template
        else:
            override = Path(args.template).expanduser().resolve()
    now = now_iso(ctx)
    with store.open_job(paths, imported.job_id, command="resume") as job:
        pack, compiled, changed = compile_for_job(paths, job, override=override)
        new_dir = str(pack.dir.resolve())
        events.append(
            job,
            "resumed",
            at=now,
            via="resume",
            file=Path(args.job_file).name,
            template=pack.template.name,
            pack_dir_changed=new_dir != job.pack_dir,
        )
        job.pack_dir = new_dir
        record_template_change(job, changed, now=now)
        copy_notice(paths, job, now=now)
        view = state.view(job, compiled, today=today_str(compiled))
        resp = resume_card(
            paths, job, compiled, view, command="resume", changed=changed
        )
        store.save(paths, job)
    return resp
