"""``finish`` (interview mode). Owner: WP-L.

``finish <job> [--draft] [--no-pdf] [--review-copy]``. Exit 0 / 3 (gaps listed) / 9 / 10 / 11. State done on success; ``handoff: pdf`` when PDF failed.

The pipeline itself is ``render.renderer.render_job`` (WP-C3); this command
does what DESIGN.md §9.7 leaves to it: lock the job, resolve and compile the
pack (OVL005 when the template changed), call the renderer, then append the
``render`` events and outputs, copy the renderer's findings into
``job.warnings``, set ``done`` (not for ``--draft``), write the record and
save. Gaps are a Response with exit 3, not an exception (DESIGN.md §11.3); a
render failure appends ``render_failed``, saves (every answer kept) and
raises. ``fill`` and ``batch`` reuse :func:`finish_job`.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from coquill_engine.context import RunContext
from coquill_engine.errors import (
    CoquillError,
    IncompleteError,
    JobNotFound,
    ModeError,
    StateConflict,
    UsageError,
)
from coquill_engine.schema.common import Mode, Severity
from coquill_engine.schema.job import JobFile, JobStatus
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import (
    CheckResult,
    ErrorInfo,
    Gap,
    OutputInfo,
    Response,
    State,
)

_STATE = {
    JobStatus.COLLECTING: State.COLLECTING,
    JobStatus.REVIEW: State.REVIEW,
    JobStatus.DONE: State.DONE,
    JobStatus.CANCELLED: State.CANCELLED,
}


def job_state(job: JobFile) -> State:
    return _STATE[job.status]


def require_paths(ctx: RunContext) -> Any:
    if ctx.paths is None:
        raise UsageError("no project folder could be found", hint="pass --project DIR")
    return ctx.paths


def check_job_id(identifier: str, command: str) -> None:
    from coquill_engine.paths import classify_id

    kind = classify_id(identifier)
    if kind == "workspace":
        raise ModeError(
            f"{identifier} is an authoring workspace; {command} takes a job id",
            hint="authoring commands are `author <stage> author/<pack>`",
        )
    if kind != "job":
        raise JobNotFound(
            f"{identifier!r} is not a job id",
            hint="job ids look like nda_2026-11-29_01; `status` lists them",
        )


def rel(paths: Any, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(paths.root.resolve()).as_posix()
    except ValueError:
        return str(path)


def deliver(paths: Any, job: JobFile) -> str | None:
    """Scratch folder: the job file to hand to the user (DESIGN.md §9.9)."""
    from coquill_engine import paths as P

    return None if paths.connected else str(P.job_file(paths, job.job_id))


def _add_warning(job: JobFile, finding: Finding) -> None:
    key = (finding.code, finding.subject, finding.message)
    if not any((w.code, w.subject, w.message) == key for w in job.warnings):
        job.warnings.append(finding)


def compile_for_job(paths: Any, job: JobFile, *, now: str) -> tuple[Any, Any]:
    """(pack, compiled) for a job: resolve by DESIGN.md §9.9, compile (cache
    fallback in the job folder). A template whose hash differs from the
    job's adds a ``status_warning`` event and OVL005; the overlay's own OVL005
    (edited after approval) is copied into ``job.warnings`` too."""
    from coquill_engine import paths as P
    from coquill_engine.job import events
    from coquill_engine.lint.registry import make
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import resolve_for_job

    pack = resolve_for_job(
        job.pack_dir, job.pack, job.template_sha256, list(paths.template_search)
    )
    compiled = compile_pack(pack, cache_dirs=[P.job_dir(paths, job.job_id)])
    if job.template_sha256 and compiled.template.sha256 != job.template_sha256:
        if not any(
            e.kind == "status_warning"
            and e.data.get("template_sha256") == compiled.template.sha256
            for e in job.events
        ):
            events.append(
                job,
                "status_warning",
                at=now,
                code="OVL005",
                template_sha256=compiled.template.sha256,
                job_template_sha256=job.template_sha256,
            )
        _add_warning(
            job,
            make(
                "OVL005",
                subject=job.pack,
                job_template_sha256=job.template_sha256,
                template_sha256=compiled.template.sha256,
            ),
        )
    for f in compiled.findings:
        if f.code == "OVL005":
            _add_warning(job, f)
    return pack, compiled


def _checks(outcome: Any, *, pdf: bool, review_copy: bool) -> list[CheckResult]:
    rules = [f for f in outcome.findings if f.code == "RUL001"]
    checks = [
        CheckResult("completeness", "ok"),
        CheckResult(
            "rules",
            "warn" if rules else "ok",
            "; ".join(f"{f.subject}: {f.message}" for f in rules) or None,
        ),
        CheckResult("render", "ok", "strict, sandboxed"),
    ]
    out = [f for f in outcome.findings if f.code in ("OUT002", "OUT008")]
    checks.append(
        CheckResult(
            "output",
            "warn" if out else "ok",
            "; ".join(f.message for f in out) or None,
        )
    )
    leak = [f for f in outcome.findings if f.code == "OUT010"]
    checks.append(
        CheckResult(
            "scrub",
            "fail" if leak else "ok",
            "; ".join(f.message for f in leak) or None,
        )
    )
    if review_copy:
        checks.append(CheckResult("review_copy", "ok"))
    if not pdf:
        checks.append(CheckResult("pdf", "skip", "--no-pdf"))
    elif outcome.handoffs:
        checks.append(CheckResult("pdf", "warn", outcome.handoffs[0].reason))
    else:
        checks.append(CheckResult("pdf", "ok"))
    return checks


def last_render_outputs(job: JobFile) -> list[Any]:
    """The outputs of the job's latest successful render (one ``finish``),
    as their current records (paths after any sign-off rename). ``status``
    can list them with :func:`output_infos`."""
    run: list[Any] = []
    for ev in reversed(job.events):
        if ev.kind == "render":
            run.append(ev)
        elif run:
            break
    found: list[Any] = []
    for ev in reversed(run):
        sha, kind = ev.data.get("sha256"), ev.data.get("output_kind")
        if not sha:
            continue
        for o in reversed(job.outputs):
            if o.sha256 == sha and o.kind == kind:
                if o not in found:
                    found.append(o)
                break
    return found


def missing_outputs(paths: Any, job: JobFile) -> list[str]:
    """Outputs of the latest render no longer in the job folder."""
    from coquill_engine import paths as P

    d = P.job_dir(paths, job.job_id)
    return [
        rel(paths, d / o.path)
        for o in last_render_outputs(job)
        if not (d / o.path).is_file()
    ]


def output_infos(paths: Any, job: JobFile) -> list[OutputInfo]:
    """``outputs:`` lines for the latest render (and the record), for
    ``finish`` replays and ``status <job>``. A file deleted since keeps its
    line (see :func:`missing_outputs` for the warning)."""
    from coquill_engine import paths as P

    d = P.job_dir(paths, job.job_id)
    infos = [
        OutputInfo(o.kind, rel(paths, d / o.path), o.draft)
        for o in last_render_outputs(job)
    ]
    if infos and (d / "record.md").is_file():
        infos.append(OutputInfo("record", rel(paths, d / "record.md")))
    return infos


def replay_done(
    paths: Any,
    job: JobFile,
    *,
    command: str,
    draft: bool = False,
    review_copy: bool = False,
) -> Response:
    """``finish`` on a done job is a retry (PRD §5.2: retries are harmless):
    the same outputs again, nothing rendered, nothing written. Options the
    earlier finish did not have (``--draft``, ``--review-copy``) are not
    applied, and the response says so; an output deleted since is named."""
    extra: list[CheckResult] = []
    unapplied = []
    if draft:
        unapplied.append("--draft")
    if review_copy and not any(
        o.kind == "review_docx" for o in last_render_outputs(job)
    ):
        unapplied.append("--review-copy")
    if unapplied:
        extra.append(
            CheckResult(
                "options",
                "warn",
                "the job is already done, so "
                + " and ".join(unapplied)
                + " were not applied; nothing was rendered",
            )
        )
    missing = missing_outputs(paths, job)
    for path in missing:
        extra.append(
            CheckResult("missing", "fail", f"{path} has been deleted since the render")
        )
    error = None
    if missing:  # DESIGN.md §21 RV11: a replay only when every output exists
        error = ErrorInfo(
            code=StateConflict.code,
            message=f"{len(missing)} output(s) of the earlier finish are missing; "
            "nothing was rendered",
            hint=f"reopen {job.job_id}, then finish it again",
        )
    resp = Response(
        state=State.DONE,
        mode=Mode.INTERVIEW,
        command=command,
        exit_code=0,
        job=job.job_id,
        replayed=True,
        outputs=output_infos(paths, job),
        checks=[
            CheckResult(
                "finish",
                "ok",
                "already done: these are the outputs of the earlier finish; "
                "nothing was rendered again",
            )
        ]
        + extra,
        findings=list(job.warnings),
        deliver=deliver(paths, job),
        error=error,
    )
    if error is not None:
        resp.exit_code = int(StateConflict.exit_code)
    return resp


def remove_orphans(paths: Any, job: JobFile, compiled: Any, *, now: str) -> list[str]:
    """Files a killed ``finish`` left behind: ``.partial`` staging names, and
    files with exactly a name this job's render produces (``<stem>.docx``,
    ``.txt``, ``.md``, ``.pdf``, ``.review.docx`` and the ``_DRAFT`` forms) that no
    ``job.outputs`` record covers. Removed before rendering again and logged;
    anything else in the folder (the user's own files) is never touched
    (DESIGN.md §9.7, §21 RV6)."""
    import shutil

    from coquill_engine import paths as P
    from coquill_engine.job import events
    from coquill_engine.render.renderer import DRAFT_SUFFIX, output_stem

    d = P.job_dir(paths, job.job_id)
    if not d.is_dir():
        return []
    stem = output_stem(job, compiled)
    if stem.endswith(DRAFT_SUFFIX):
        stem = stem[: -len(DRAFT_SUFFIX)]
    # exactly the names a render of this job can produce (DESIGN.md §21,
    # RV6): never a prefix match, so the user's own files stay
    producible = {
        base + ext
        for base in (stem, stem + DRAFT_SUFFIX)
        for ext in (".docx", ".txt", ".md", ".pdf", ".review.docx")
    }
    known = {o.path for o in job.outputs}
    removed: list[str] = []
    for p in sorted(d.iterdir()):
        if p.name.endswith(".partial"):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
            removed.append(p.name)
            continue
        if p.is_file() and p.name in producible and p.name not in known:
            p.unlink()
            removed.append(p.name)
    if removed:
        events.append(job, "status_warning", at=now, orphans_removed=removed)
    return removed


def wants_markdown(pack: Any) -> bool:
    """A pack that was handed over as text gets a Markdown rendition of its
    document beside the ``.docx`` (DESIGN.md §27)."""
    from coquill_engine.template.takein import origin

    data = origin(getattr(pack, "dir", None))
    return bool(data) and data.get("format") in ("markdown", "text")


def finish_job(
    paths: Any,
    job: JobFile,
    pack: Any,
    compiled: Any,
    *,
    command: str,
    draft: bool = False,
    pdf: bool = True,
    review_copy: bool = False,
) -> Response:
    """Render ``job`` (already loaded and locked by the caller) and update it
    in memory as DESIGN.md §9.7 says; the caller saves. Returns the Response
    (exit 3 with gaps when incomplete). A render failure appends
    ``render_failed`` and re-raises; the caller must still save."""
    from coquill_engine import paths as P
    from coquill_engine import util
    from coquill_engine.job import events
    from coquill_engine.render.record import write_record
    from coquill_engine.render.renderer import render_job
    from coquill_engine.schema._base import from_jsonable

    if job.status is JobStatus.CANCELLED:
        raise StateConflict(f"job {job.job_id} is cancelled; it cannot be rendered")
    if job.status is JobStatus.DONE:
        return replay_done(
            paths, job, command=command, draft=draft, review_copy=review_copy
        )
    now = util.utc_now_iso()
    job_dir = P.job_dir(paths, job.job_id)
    recovered = remove_orphans(paths, job, compiled, now=now)
    try:
        outcome = render_job(
            job,
            compiled,
            pack.template,
            job_dir,
            draft=draft,
            pdf=pdf,
            review_copy=review_copy,
            markdown=wants_markdown(pack),
        )
    except IncompleteError as exc:
        gaps = [from_jsonable(Gap, g) for g in exc.details.get("gaps", [])]
        findings = [
            from_jsonable(Finding, f)
            for f in exc.details.get("findings", [])
            if f.get("code") in ("RUL001", "RUL002")
        ]
        return Response(
            state=job_state(job),
            mode=Mode.INTERVIEW,
            command=command,
            exit_code=int(exc.exit_code),
            job=job.job_id,
            gaps=gaps,
            findings=findings + list(job.warnings),
            deliver=deliver(paths, job),
        )
    except CoquillError as exc:
        events.append(
            job,
            "render_failed",
            at=now,
            code=exc.code,
            error=exc.message,
            draft=draft,
        )
        raise

    leak = [f for f in outcome.findings if f.code == "OUT010"]
    if leak:  # DESIGN.md §21: metadata left after the scrub is a failed render
        from coquill_engine.errors import OutputCheckFailed

        for o in outcome.outputs:
            try:
                (job_dir / o.path).unlink()
            except FileNotFoundError:
                pass
        msg = "; ".join(f.message for f in leak)
        events.append(
            job, "render_failed", at=now, code="OUT010", error=msg, draft=draft
        )
        raise OutputCheckFailed(
            f"metadata was left in the document after the scrub: {msg}; "
            "no output was kept",
            hint="fix the template's document properties (lint), then finish again",
            details={"findings": [f.code for f in leak]},
        )
    # DESIGN.md §21 "Pending values": a draft that prints [PENDING: …]
    # markers says so (check line, OUT015 on the job, render event flag)
    pending = list(getattr(outcome, "pending", None) or [])
    for o in outcome.outputs:
        events.append(
            job,
            "render",
            at=now,
            path=o.path,
            output_kind=o.kind,
            sha256=o.sha256,
            version=o.version,
            draft=o.draft,
            pending_markers=bool(pending),
        )
    for h in outcome.handoffs:
        events.append(job, "render", at=now, output_kind=h.step, handoff=h.reason)
    job.outputs.extend(outcome.outputs)
    for f in outcome.findings:
        _add_warning(job, f)
    # an earlier draft's OUT015 does not describe this render (the render
    # events keep the history)
    job.warnings = [w for w in job.warnings if w.code != "OUT015"]
    if pending:
        from coquill_engine.lint.registry import make

        _add_warning(job, make("OUT015", subject=job.job_id, fields=", ".join(pending)))
    if not draft:
        job.status = JobStatus.DONE
    job.updated_at = now
    records = write_record(job, compiled, job_dir)

    outputs = [
        OutputInfo(o.kind, rel(paths, job_dir / o.path), o.draft)
        for o in outcome.outputs
    ]
    outputs.append(OutputInfo("record", rel(paths, records[0])))
    checks = _checks(outcome, pdf=pdf, review_copy=review_copy)
    if pending:
        checks.append(
            CheckResult(
                "pending",
                "warn",
                "printed as [PENDING: …]: " + ", ".join(pending),
            )
        )
    if recovered:
        checks.append(
            CheckResult(
                "recovered",
                "warn",
                "removed files left by an interrupted render: " + ", ".join(recovered),
            )
        )
    signed = job.signoff is not None
    if any(o.draft for o in outcome.outputs) and not draft and not signed:
        checks.append(
            CheckResult(
                "signoff",
                "warn",
                (
                    f"draft until signed off: signoff {job.job_id}"
                    if not job.unattended
                    else "unattended run: no human review; it cannot be signed off"
                ),
            )
        )
    if draft:
        checks.append(
            CheckResult(
                "draft",
                "warn",
                "[PENDING] markers: this render does not finish the job and "
                "cannot be signed off",
            )
        )
    return Response(
        state=job_state(job),
        mode=Mode.INTERVIEW,
        command=command,
        exit_code=0,
        job=job.job_id,
        handoffs=list(outcome.handoffs),
        outputs=outputs,
        checks=checks,
        findings=[f for f in job.warnings if f.severity is not Severity.NOTE]
        + [f for f in job.warnings if f.severity is Severity.NOTE],
        deliver=deliver(paths, job),
    )


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine import util
    from coquill_engine.job import store

    paths = require_paths(ctx)
    check_job_id(args.job, "finish")
    with store.open_job(paths, args.job, command="finish") as job:
        if job.status is JobStatus.DONE:
            return replay_done(
                paths,
                job,
                command="finish",
                draft=bool(args.draft),
                review_copy=bool(args.review_copy),
            )
        events_before = len(job.events)
        try:
            pack, compiled = compile_for_job(paths, job, now=util.utc_now_iso())
            resp = finish_job(
                paths,
                job,
                pack,
                compiled,
                command="finish",
                draft=bool(args.draft),
                pdf=not args.no_pdf,
                review_copy=bool(args.review_copy),
            )
        except CoquillError:
            if len(job.events) > events_before:
                store.save(paths, job)
            raise
        if len(job.events) > events_before:
            store.save(paths, job)
    return resp
