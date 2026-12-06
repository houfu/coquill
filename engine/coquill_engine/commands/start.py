"""``start`` (interview mode). Owner: WP-D.

``start <template> [--from-job JOB] [--in FILE]``. Body optional (empty = no values; ``!turn`` optional, default 1). Retried identical start returns the same job (replayed). Warns on non-ready packs (GEN-5). Shows the first-run notice when no acknowledgement exists. Exit 0 / 4 (some lines rejected) / 5 (body refused, including a ``!turn`` other than 1: start is turn 1) / 9 (template invalid).

Order (nothing is created before every refusal had its chance): read and
parse the body, load and compile the pack, compute the start fingerprint and
look for a replayable start, then ``store.create`` (which reserves the job
folder), fill in the pack identity, take the lock, copy from ``--from-job``,
apply the body as turn 1 (or its ``!turn``), build the response, record the
turn, save. A pack that is not ready carries PCK007 (a warning finding).

``!role <lawyer|supervised|self>`` in the body records the first-run notice
acknowledgement in the same call (as ``notice --role``) and the response
prints the notice in that role's wording; without a role and with no
acknowledgement on file the notice is shown as before. The start
fingerprint covers the pack (name and folder), the template and overlay
hashes, the body and ``--from-job``. An ``--in`` file is consumed only once
the job is saved (or the start replayed).
"""

from __future__ import annotations

import argparse
import re

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def not_ready(pack: str, status: str):
    """PCK007 (warning, GEN-5) for any effective status other than ready."""
    from coquill_engine.lint.registry import make

    if status == "ready":
        return None
    return make("PCK007", subject=pack, pack=pack, status=status)


_ROLE_RE = re.compile(r"!role(?:[ \t]+(\S*))?[ \t]*")


def split_role(text: str) -> tuple[str, str | None]:
    """Take ``!role <role>`` lines out of a start body (the first-run notice
    acknowledged in the same call as ``notice --role``). Done here, before
    the grammar, until ``!role`` is part of the ``set`` grammar contract; the
    rest of the body (and its hash) is what the grammar sees. An unknown role
    refuses the body (exit 5, nothing created)."""
    from coquill_engine.errors import GrammarError
    from coquill_engine.job.notices import ROLES

    role = None
    kept = []
    for n, line in enumerate(text.split("\n"), start=1):
        m = _ROLE_RE.fullmatch(line)
        if m is None:
            kept.append(line)
            continue
        if m.group(1) not in ROLES:
            raise GrammarError(
                f"line {n}: !role takes one of {', '.join(ROLES)}; nothing was created",
                hint="ask the user's role: !role lawyer, !role supervised or !role self",
            )
        role = m.group(1)
    return "\n".join(kept), role


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    import hashlib

    from coquill_engine import util
    from coquill_engine.commands.setvals import (
        cache_dirs,
        consume,
        copy_notice,
        job_response,
        now_iso,
        parse_text,
        read_text,
        replay,
        require_paths,
        today_str,
    )
    from coquill_engine.errors import GrammarError, ModeError
    from coquill_engine.job import apply, notices, state, store, turns
    from coquill_engine.paths import classify_id, job_file
    from coquill_engine.schema._base import to_jsonable
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.takein import require_fields, resolve_template

    paths = require_paths(ctx)
    if classify_id(args.template) == "workspace":
        raise ModeError(
            f"{args.template} is an authoring workspace, not a template",
            hint=f"use the author commands, e.g. `author status {args.template}`",
        )
    source = store.load(paths, args.from_job) if args.from_job else None
    text, transport = read_text(ctx, args.in_file, paths.inbox)
    text, role = split_role(text)
    body = parse_text(text, transport, require_turn=False)
    if body.turn is None:
        body.turn = 1
    elif body.turn != 1:
        raise GrammarError(
            f"a start body is turn 1, but it says !turn {body.turn}; nothing was created",
            hint="leave !turn out of the start body (or write !turn 1); "
            "later messages go to set <job>",
        )

    pack = resolve_template(args.template, paths)
    compiled = compile_pack(pack, cache_dirs=cache_dirs(paths))
    require_fields(pack, compiled)
    template_sha = util.sha256_file(pack.template)
    # the pack's identity is part of the fingerprint: two packs sharing a
    # byte-identical .docx are different templates (another overlay, name)
    fingerprint = hashlib.sha256(
        "\0".join(
            [
                pack.name,
                str(pack.dir.resolve()),
                template_sha,
                compiled.overlay.sha256 or "-",
                body.body_sha256,
                args.from_job or "",
            ]
        ).encode("utf-8")
    ).hexdigest()
    again = store.find_replayable_start(paths, fingerprint)
    if again is not None and again.pack == pack.name:
        rec = again.turns.get(str(body.turn))
        if rec is not None and rec.body_sha256 == body.body_sha256:
            consume(args.in_file, paths.inbox)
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
            copied = apply.copy_from_job(job, source, compiled, now=now, body=body)
        out = apply.apply_body(job, compiled, body, now=now, today=today)
        if copied is not None:
            out.lines[:0] = copied.lines
            out.first_seq = copied.first_seq
        if role is not None:  # the acknowledgement rides on the start call
            notices.record_ack(paths, role, at=now)
        copy_notice(paths, job, now=now)
        view = state.view(job, compiled, today=today)
        resp = job_response("start", paths, job, view, out=out, recording=body.turn)
        if job.notice is None:
            resp.notice = notices.notice_text(None)
        elif role is not None:
            resp.notice = notices.notice_text(role)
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
    consume(args.in_file, paths.inbox)  # only once the job is saved
    return resp
