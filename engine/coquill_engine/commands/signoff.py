"""``signoff`` (interview mode). Owner: WP-L.

``signoff <job> [--by NAME]``; body (preferred) ``by: <name>`` then ``!end``. Records reviewer, time, output hash; renames ``_DRAFT`` outputs to final (GEN-10). Exit 12 for unattended jobs, packs without review, or no output.

Only the file names change: the bytes of every output stay as rendered, so
nothing is marked inside the document (the recorded ``output_sha256`` is the
hash of that same file before and after). The body wins over ``--by``; the
argument is used only when the body is empty (DESIGN.md §15.7). A second
``signoff`` by the same reviewer is a replay (nothing changes); by another
reviewer it is a StateConflict. Outputs of ``--draft`` renders (``[PENDING]``
markers) can never be signed off: the job must be ``done``, and a ``--draft``
render never makes it so.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.errors import (
    GrammarError,
    InputRefused,
    StateConflict,
    TruncatedInput,
    UsageError,
)
from coquill_engine.schema.common import Mode
from coquill_engine.schema.job import JobFile, JobStatus, OutputRecord, Signoff
from coquill_engine.schema.response import CheckResult, OutputInfo, Response, State

DRAFT = "_DRAFT"


def parse_signoff_body(text: str) -> str | None:
    """``by: <name>`` then ``!end``; None for an empty body."""
    lines = [ln for ln in text.split("\n")]
    content = [ln for ln in lines if ln.strip()]
    if not content:
        return None
    if content[-1].strip() != "!end":
        raise TruncatedInput(
            "the body has no final !end line; nothing was recorded",
            hint="send: by: <reviewer name>, then !end",
        )
    name = None
    for ln in content[:-1]:
        key, sep, value = ln.partition(":")
        if not sep or key.strip() != "by":
            raise GrammarError(
                f"signoff takes one line `by: <name>`, got {ln.strip()!r}",
                hint="send: by: <reviewer name>, then !end",
            )
        if name is not None:
            raise GrammarError("give the reviewer once: by: <name>")
        name = value.strip()
    if not name:
        raise GrammarError(
            "the reviewer's name is empty", hint="send: by: <reviewer name>, then !end"
        )
    return name


def _ends_with_end(buf: bytes) -> bool:
    lines = [ln for ln in buf.replace(b"\r", b"\n").split(b"\n") if ln.strip()]
    return bool(lines) and lines[-1].strip() == b"!end"


def read_stdin_bounded(
    stdin, *, allow_silent: bool, wait: float | None = None
) -> bytes:
    """Read a body from stdin without ever waiting without limit.

    * Nothing at all within ``wait`` seconds (the interview commands' bound,
      ``commands.setvals.STDIN_WAIT_SECONDS``): refused (exit 5), or an empty
      body when ``allow_silent`` (``--by`` was given).
    * Data keeps arriving in pieces: each piece gets the same ``wait``.
    * As soon as the body read so far ends with a ``!end`` line, reading
      stops: the writer need not close the stream (no wait for end-of-file).
    * End-of-file ends the body as usual.
    Where readiness cannot be told (Windows, no file descriptor) this falls
    back to the plain read."""
    import os

    from coquill_engine.commands.setvals import STDIN_WAIT_SECONDS
    from coquill_engine.job import setgrammar

    wait = STDIN_WAIT_SECONDS if wait is None else wait
    if stdin is None:
        return b""
    try:
        fd = stdin.fileno()
        if os.name == "nt" or os.isatty(fd):
            raise OSError("cannot poll")
        import select
    except (AttributeError, ValueError, OSError, ImportError):
        raw, _ = setgrammar.read_body(stdin, None, inbox=None)
        return raw
    buf = b""
    while True:
        try:
            ready, _, _ = select.select([fd], [], [], wait)
        except (OSError, ValueError):
            raw, _ = setgrammar.read_body(stdin, None, inbox=None)
            return buf + raw
        if not ready:
            if buf:
                return buf  # it stopped arriving: the parser judges it
            if allow_silent:
                return b""
            raise InputRefused(
                f"no body arrived on standard input within {wait:g} seconds; "
                "nothing was recorded",
                hint="send: by: <reviewer name>, then !end, in a quoted "
                "here-document (or with --in <file>)",
            )
        chunk = os.read(fd, 65536)
        if not chunk:
            return buf  # end of file
        buf += chunk
        if len(buf) > setgrammar.MAX_BODY_BYTES:
            from coquill_engine.errors import BodyTooLarge

            raise BodyTooLarge("the body is too large")
        if _ends_with_end(buf):
            return buf


def _reviewer(args: argparse.Namespace, ctx: RunContext, inbox: Path) -> str:
    from coquill_engine.job import setgrammar
    from coquill_engine.schema.common import FieldType
    from coquill_engine.values.normalise import normalise

    in_file = Path(args.in_file) if getattr(args, "in_file", None) else None
    if in_file is not None:
        raw, _ = setgrammar.read_body(None, in_file, inbox=inbox)
    else:
        raw = read_stdin_bounded(ctx.stdin, allow_silent=bool(args.by))
    name = parse_signoff_body(setgrammar.decode(raw))
    if name is None:
        name = (args.by or "").strip() or None
    if not name:
        raise UsageError(
            "signoff needs the reviewer's name",
            hint="send a body: by: <reviewer name>, then !end",
        )
    name = normalise(name, FieldType.TEXT).text
    if not name:
        raise InputRefused("the reviewer's name is empty after normalisation")
    setgrammar.consume_inbox_file(in_file, inbox)
    return name


def _final_name(path: str) -> str:
    """``x_DRAFT.docx`` -> ``x.docx``; ``x_DRAFT.review.docx`` -> ``x.review.docx``."""
    head, sep, tail = path.rpartition(DRAFT + ".")
    return head + "." + tail if sep else path


def latest_outputs(job: JobFile) -> list[OutputRecord]:
    """The last record per kind for the job's current version."""
    latest: dict[str, OutputRecord] = {}
    for o in job.outputs:
        if o.version == job.version:
            latest[o.kind] = o
    return list(latest.values())


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine import paths as P
    from coquill_engine import util
    from coquill_engine.commands.finish import (
        check_job_id,
        compile_for_job,
        deliver,
        rel,
        require_paths,
    )
    from coquill_engine.job import events, store
    from coquill_engine.render.record import write_record

    paths = require_paths(ctx)
    check_job_id(args.job, "signoff")
    job_dir = P.job_dir(paths, args.job)
    with store.open_job(paths, args.job, command="signoff") as job:
        by = _reviewer(args, ctx, job_dir / "inbox")
        if job.unattended:
            raise StateConflict(
                f"job {job.job_id} was an unattended run (fill/batch): it records "
                "no human review and cannot be signed off",
                hint="run the interview (start ... finish) for a reviewed document",
            )
        if not job.review_required:
            raise StateConflict(
                f"the pack of {job.job_id} does not require review: its outputs "
                "are already final"
            )
        if job.status is not JobStatus.DONE:
            raise StateConflict(
                f"job {job.job_id} is {job.status.value}; sign-off needs a finished "
                "render",
                hint=f"finish {job.job_id} first (a --draft render cannot be signed off)",
            )
        outputs = latest_outputs(job)
        docx = next((o for o in outputs if o.kind == "docx"), None)
        if docx is None:
            raise StateConflict(f"job {job.job_id} has no output to sign off")
        if job.signoff is not None:
            if job.signoff.by != by:
                raise StateConflict(
                    f"{job.job_id} was already signed off by {job.signoff.by}"
                )
            return _response(paths, job, outputs, replayed=True)

        now = util.utc_now_iso()
        moves: list[tuple[OutputRecord, Path, Path]] = []
        for o in outputs:
            src = job_dir / o.path
            if not src.is_file():
                raise StateConflict(f"{o.path} is missing from the job folder")
            if util.sha256_file(src) != o.sha256:
                raise StateConflict(
                    f"{o.path} changed after it was rendered; it cannot be signed off",
                    hint=f"reopen {job.job_id} and finish again",
                )
            moves.append((o, src, job_dir / _final_name(o.path)))
        for o, src, dst in moves:
            if src != dst:
                os.replace(src, dst)
            o.path = dst.name
            o.draft = False
        final = job_dir / docx.path
        job.signoff = Signoff(
            by=by, at=now, output_sha256=docx.sha256, output_path=docx.path
        )
        events.append(
            job,
            "signoff",
            at=now,
            by=by,
            output_path=docx.path,
            output_sha256=util.sha256_file(final),
            renamed=[[src.name, dst.name] for _, src, dst in moves],
        )
        try:
            _, compiled = compile_for_job(paths, job, now=now)
        except Exception:  # noqa: BLE001 - the record needs it; fall back below
            compiled = None
        if compiled is not None:
            write_record(job, compiled, job_dir)
        store.save(paths, job)
        resp = _response(paths, job, outputs, replayed=False)
        if compiled is None:
            resp.checks.append(
                CheckResult(
                    "record", "warn", "template not found; record not rewritten"
                )
            )
        resp.deliver = deliver(paths, job)
        return resp


def _response(paths, job, outputs, *, replayed: bool) -> Response:
    from coquill_engine import paths as P
    from coquill_engine.commands.finish import rel

    d = P.job_dir(paths, job.job_id)
    infos = [OutputInfo(o.kind, rel(paths, d / o.path), False) for o in outputs]
    if (d / "record.md").is_file():
        infos.append(OutputInfo("record", rel(paths, d / "record.md")))
    s = job.signoff
    return Response(
        state=State.DONE,
        mode=Mode.INTERVIEW,
        command="signoff",
        job=job.job_id,
        replayed=replayed,
        outputs=infos,
        checks=[
            CheckResult(
                "signoff",
                "ok",
                f"by {s.by} at {s.at}; sha256 {s.output_sha256}",
            )
        ],
    )
