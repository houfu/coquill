"""``set`` (interview mode). Owner: WP-D.

``set <job> [--in FILE]``. Body required with ``!turn n``. Exit 0 / 4 / 5 / 8 / 12 (cancelled or done: reopen first).

This module also holds the helpers the other interview commands share
(resolving and compiling a job's pack, building a job Response, the footer,
``deliver:``, turn replay, copying the notice acknowledgement). They live here
because ``set`` is the command they serve most; the other command modules
import them lazily. Standard library plus vendored Jinja2/PyYAML only
(DESIGN.md §1 R1, R3).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

# --------------------------------------------------------------------- shared


def require_paths(ctx: RunContext):
    from coquill_engine.errors import InternalError

    if ctx.paths is None:
        raise InternalError("project folder discovery failed")
    return ctx.paths


def now_iso(ctx: RunContext) -> str:
    """ISO 8601 UTC with ``Z``, second precision (``COQUILL_NOW`` honoured)."""
    import datetime as dt

    now = ctx.now
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return (
        now.astimezone(dt.timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def today_str(compiled) -> str:
    """Today in the pack's timezone, ``YYYY-MM-DD``."""
    from coquill_engine.render.context import today_for

    return today_for(compiled).isoformat()


def cache_dirs(paths, job_id: str | None = None) -> list[Path]:
    """Fallback cache locations after the pack's own (DESIGN.md §4.4)."""
    from coquill_engine.paths import job_dir

    dirs: list[Path] = []
    if job_id:
        dirs.append(job_dir(paths, job_id))
    dirs.append(paths.state / "cache")
    return dirs


def template_changed_finding(job, actual_sha: str):
    from coquill_engine.lint.registry import make

    return make(
        "OVL005",
        subject=job.pack,
        job_template_sha256=job.template_sha256,
        template_sha256=actual_sha,
    )


def compile_for_job(paths, job, *, override: Path | None = None):
    """(pack, compiled, changed) for a job (DESIGN.md §9.9 pack resolution).
    ``changed`` is an OVL005 Finding when the template found differs from the
    one the job started with, else None."""
    from coquill_engine import util
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import resolve_for_job

    pack = resolve_for_job(
        job.pack_dir,
        job.pack,
        job.template_sha256,
        paths.template_search,
        override=override,
    )
    compiled = compile_pack(pack, cache_dirs=cache_dirs(paths, job.job_id))
    actual = util.sha256_file(pack.template)
    changed = None
    if job.template_sha256 and actual != job.template_sha256:
        changed = template_changed_finding(job, actual)
    return pack, compiled, changed


def record_template_change(job, changed, *, now: str) -> None:
    """A mutating command found a changed template: one ``status_warning``
    event and OVL005 in ``job.warnings`` (once per template hash)."""
    from coquill_engine.job import events

    if changed is None:
        return
    sha = changed.data.get("template_sha256")
    if any(
        w.code == "OVL005" and (w.data or {}).get("template_sha256") == sha
        for w in job.warnings
    ):
        return
    events.append(
        job,
        "status_warning",
        at=now,
        code="OVL005",
        template_sha256=sha,
        message="template changed since the job started",
    )
    job.warnings.append(changed)


def copy_notice(paths, job, *, now: str) -> None:
    """Copy the project's acknowledgement into a job that has none (so a
    scratch-folder job carries its own; DESIGN.md §9.6)."""
    from coquill_engine.job import events, notices

    if job.notice is not None:
        return
    ack = notices.current_ack(paths)
    if ack is None:
        return
    job.notice = ack
    events.append(
        job, "notice_ack", at=now, role=ack.role, notice_version=ack.notice_version
    )


def footer(job, recording: int | None = None):
    """``next: !turn <n>``: one more than every turn used, counting the turn
    this call is recording (``next_turn`` before ``record_turn`` would still
    return it)."""
    from coquill_engine.job import setgrammar, turns
    from coquill_engine.schema.response import Footer

    nxt = turns.next_turn(job)
    if recording is not None:
        nxt = max(nxt, recording + 1)
    return Footer(
        next_turn=nxt,
        terminator=job.terminator or setgrammar.terminator_for(job.job_uid),
    )


def deliver_for(paths, job, state) -> str | None:
    """Scratch folder: the job file to hand to the user at review, done and
    cancelled (DESIGN.md §9.9)."""
    from coquill_engine.paths import job_file
    from coquill_engine.schema.response import State

    if paths.connected:
        return None
    if state in (State.REVIEW, State.DONE, State.CANCELLED):
        return str(job_file(paths, job.job_id))
    return None


def state_of(status) -> Any:
    from coquill_engine.schema.response import State

    return State(status.value)


def job_response(
    command: str,
    paths,
    job,
    view,
    *,
    out=None,
    recording: int | None = None,
    asks: bool = True,
    review: bool = True,
) -> Response:
    """The Response every job command builds from ``state.view``: state, the
    index, hidden fields, asks and cards (collecting), the table (review),
    rule findings, progress, ``deliver:`` and the footer. Everything is passed
    on untrimmed; the formatter decides shrinking."""
    from coquill_engine.errors import ExitCode
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State

    state = state_of(view.status)
    resp = Response(state=state, mode=Mode.INTERVIEW, command=command, job=job.job_id)
    if out is not None:
        resp.lines = list(out.lines)
        resp.changes = list(out.changes)
        resp.gates = list(out.gates)
        if out.rejected:
            resp.exit_code = int(ExitCode.PARTIAL)
    if state in (State.COLLECTING, State.REVIEW):
        resp.index = view.index
        resp.hidden = list(view.hidden)
        if asks:
            resp.asks = list(view.asks)
            resp.cards = list(view.cards)
        if review:
            resp.review = view.review
        resp.progress = view.progress
        resp.findings = list(view.rules)
        resp.footer = footer(job, recording)
    resp.deliver = deliver_for(paths, job, state)
    return resp


def replay(rec) -> Response:
    """The stored response of a turn, re-emitted with ``replayed=True`` and its
    original exit code (DESIGN.md §9.5)."""
    from coquill_engine.schema._base import from_jsonable

    resp = from_jsonable(Response, dict(rec.response))
    resp.replayed = True
    return resp


#: How long a command waits for a body on a standard input that is open but
#: silent before refusing (a here-document or a pipe delivers at once; EOF,
#: e.g. ``</dev/null``, counts as an empty body and is read immediately).
STDIN_WAIT_SECONDS = 5.0


def _stdin_ready(stdin, timeout: float) -> bool | None:
    """True when stdin has data or EOF; False when it stayed silent for
    ``timeout``; None when that cannot be told (no file descriptor, Windows):
    then the read blocks as before."""
    import os

    if stdin is None or os.name == "nt":
        return None
    try:
        fd = stdin.fileno()
    except (AttributeError, ValueError, OSError):
        return None
    try:
        if os.isatty(fd):
            return None  # read_body reads a terminal as empty
        import select

        ready, _, _ = select.select([fd], [], [], timeout)
    except (OSError, ValueError):
        return None
    return bool(ready)


def read_text(ctx: RunContext, in_file: str | None, inbox: Path) -> tuple[str, str]:
    """(decoded body text, transport). Never waits forever on an idle stdin:
    after :data:`STDIN_WAIT_SECONDS` with neither data nor EOF the command is
    refused (exit 5, nothing applied), so no body can be lost."""
    from coquill_engine.errors import InputRefused
    from coquill_engine.job import setgrammar

    if not in_file and _stdin_ready(ctx.stdin, STDIN_WAIT_SECONDS) is False:
        raise InputRefused(
            f"no body arrived on standard input within {STDIN_WAIT_SECONDS:g} "
            "seconds; nothing was applied",
            hint="send the body in a quoted here-document ending in !end "
            "(an empty body is just !end), or with --in <file>",
        )
    raw, transport = setgrammar.read_body(
        ctx.stdin, Path(in_file) if in_file else None, inbox=inbox
    )
    return setgrammar.decode(raw), transport


def parse_text(text: str, transport: str, *, require_turn: bool):
    from coquill_engine.job import setgrammar

    body = setgrammar.parse_body(text, require_turn=require_turn)
    body.transport = transport
    return body


def read_set_body(
    ctx: RunContext, in_file: str | None, inbox: Path, *, require_turn: bool
):
    """Read, decode and parse a body (DESIGN.md §10.1). Body-level refusals
    raise (exit 5, nothing applied)."""
    text, transport = read_text(ctx, in_file, inbox)
    return parse_text(text, transport, require_turn=require_turn)


def replay_now(rec, command: str, paths, job, compiled, today: str) -> Response:
    """A replayed turn: the stored per-line results (what was accepted,
    confirmed, rejected, changed, opened, closed) with the original exit code,
    plus the *current* index, asks, table, progress and footer, so a replay
    never shows a stale index or a stale ``next: !turn``."""
    from coquill_engine.job import state, turns
    from coquill_engine.schema._base import from_jsonable, to_jsonable

    view = state.view(job, compiled, today=today)
    current = to_jsonable(job_response(command, paths, job, view))
    merged = turns.replay_response(dict(rec.response), current)
    return from_jsonable(Response, merged)


def consume(in_file: str | None, inbox: Path) -> None:
    from coquill_engine.job import setgrammar

    setgrammar.consume_inbox_file(Path(in_file) if in_file else None, inbox)


# ------------------------------------------------------------------------ set


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.job import apply, state, store, turns
    from coquill_engine.paths import job_dir
    from coquill_engine.schema._base import to_jsonable

    paths = require_paths(ctx)
    store.load(paths, args.job)  # ModeError / JobNotFound before reading stdin
    inbox = job_dir(paths, args.job) / "inbox"
    body = read_set_body(ctx, args.in_file, inbox, require_turn=True)
    now = now_iso(ctx)
    with store.open_job(paths, args.job, command="set") as job:
        # an undone turn sent again is applied afresh (check_turn: None)
        rec = turns.check_turn(job, body.turn, body.body_sha256)
        _pack, compiled, changed = compile_for_job(paths, job)
        today = today_str(compiled)
        if rec is not None:
            resp = replay_now(rec, "set", paths, job, compiled, today)
            if job.events and job.events[-1].kind == "resumed":
                store.save(paths, job)  # a broken stale lock is still recorded
            consume(args.in_file, inbox)
            return resp
        out = apply.apply_body(job, compiled, body, now=now, today=today)
        record_template_change(job, changed, now=now)
        copy_notice(paths, job, now=now)
        view = state.view(job, compiled, today=today)
        resp = job_response("set", paths, job, view, out=out, recording=body.turn)
        if changed is not None:
            resp.findings.append(changed)
        turns.record_turn(
            job,
            body.turn,
            body.body_sha256,
            first_seq=out.first_seq,
            last_seq=out.last_seq,
            response=to_jsonable(resp),
        )
        store.save(paths, job)
    consume(args.in_file, inbox)  # only once the body is applied and saved
    return resp
