"""``start`` (interview mode). Owner: WP-D.

``start <template> [--from-job JOB] [--in FILE]``. Body optional (empty = no values; ``!turn`` optional, default 1). Retried identical start returns the same job (replayed). Warns on non-ready packs (GEN-5). Shows the first-run notice when no acknowledgement exists. Exit 0 / 4 (some lines rejected) / 5 (body refused, including a ``!turn`` other than 1: start is turn 1) / 9 (template invalid).

Order (nothing is created before every refusal had its chance): read and
parse the body, load and compile the pack, compute the start fingerprint and
look for a replayable start, then ``store.create`` (which reserves the job
folder), fill in the pack identity, take the lock, copy from ``--from-job``,
apply the body as turn 1 (or its ``!turn``), build the response, record the
turn, save. A pack that is not ready carries PCK007 (a warning finding).
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def not_ready(pack: str, status: str):
    """PCK007 (warning, GEN-5) for any effective status other than ready."""
    from coquill_engine.lint.registry import make

    if status == "ready":
        return None
    return make("PCK007", subject=pack, pack=pack, status=status)


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    import hashlib

    from coquill_engine import util
    from coquill_engine.commands.setvals import (
        cache_dirs,
        consume,
        copy_notice,
        job_response,
        now_iso,
        read_set_body,
        replay,
        require_paths,
        today_str,
    )
    from coquill_engine.errors import GrammarError, ModeError
    from coquill_engine.job import apply, notices, state, store, turns
    from coquill_engine.paths import classify_id, job_file
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import load_pack

    paths = require_paths(ctx)
    if classify_id(args.template) == "workspace":
        raise ModeError(
            f"{args.template} is an authoring workspace, not a template",
            hint=f"use the author commands, e.g. `author status {args.template}`",
        )
    source = store.load(paths, args.from_job) if args.from_job else None
    body = read_set_body(ctx, args.in_file, paths.inbox, require_turn=False)
    consume(args.in_file, paths.inbox)
    if body.turn is None:
        body.turn = 1
    elif body.turn != 1:
        raise GrammarError(
            f"a start body is turn 1, but it says !turn {body.turn}; nothing was created",
            hint="leave !turn out of the start body (or write !turn 1); "
            "later messages go to set <job>",
        )

    pack = load_pack(args.template, paths.template_search)
    compiled = compile_pack(pack, cache_dirs=cache_dirs(paths))
    template_sha = util.sha256_file(pack.template)
    fingerprint = hashlib.sha256(
        "\0".join([template_sha, body.body_sha256, args.from_job or ""]).encode("utf-8")
    ).hexdigest()
    again = store.find_replayable_start(paths, fingerprint)
    if again is not None:
        rec = again.turns.get(str(body.turn))
        if rec is not None and rec.body_sha256 == body.body_sha256:
            return replay(rec)

    now = now_iso(ctx)
    today = today_str(compiled)
    job = store.create(paths, pack=pack.name, today=today)
    job.pack_dir = str(pack.dir.resolve())
    job.template_sha256 = template_sha
    job.overlay_sha256 = compiled.overlay.sha256
    job.compiled_cache_key = compiled.cache_key
    job.template_status = compiled.overlay.status.value
    job.review_required = bool(compiled.overlay.review_required)
    job.start_fingerprint = fingerprint
    job.created_at = job.updated_at = now
    with util.FileLock(job_file(paths, job.job_id), command="start"):
        copied = None
        if source is not None:
            copied = apply.copy_from_job(job, source, compiled, now=now)
        out = apply.apply_body(job, compiled, body, now=now, today=today)
        if copied is not None:
            out.lines[:0] = copied.lines
            out.first_seq = copied.first_seq
        copy_notice(paths, job, now=now)
        view = state.view(job, compiled, today=today)
        resp = job_response("start", paths, job, view, out=out, recording=body.turn)
        if job.notice is None:
            resp.notice = notices.notice_text(None)
        warn = not_ready(pack.name, compiled.overlay.status.value)
        if warn is not None:
            resp.findings.append(warn)
        turns.record_turn(
            job,
            body.turn,
            body.body_sha256,
            first_seq=out.first_seq,
            last_seq=out.last_seq,
            response=to_jsonable(resp),
        )
        store.save(paths, job)
    return resp
