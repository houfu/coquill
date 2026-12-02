"""``status`` (interview mode). Owner: WP-D.

``status`` (list; state info, payload StatusList incl. stale jobs and
workspaces, last event more than 14 days ago; DESIGN.md §9.9, §17) or
``status <job> [--table N | --fields N]`` (resume card <= 400 tokens, page N
of the review table, or page N of the whole field index: every reachable
field by name, so an index too long for one response is never a dead end).
A done job's outputs travel in ``Response.outputs`` on the resume card.

Read-only: it never takes a lock and never saves. The list shows open jobs
(collecting, review) and every stale job or workspace whatever its state
(the ones ``purge`` is for). Damaged job files are reported, never hidden,
in ``StatusList.damaged`` (printed ``damaged: <path>: <reason>``).
A table page carries no ``ResumeCard`` (which would hold it to 400 tokens).
"""

from __future__ import annotations

import argparse
import datetime as dt

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

STALE_DAYS = 14
#: The resume card lists at most this many unconfirmed paths, then a count:
#: the formatter never shrinks payload lines and the card must stay <= 400.
UNCONFIRMED_MAX = 6
REMINDER = [
    "one `set` per user message with `!turn`; relay the table as given",
    "never draft the document yourself; on an error, stop",
]


def _parse_at(text: str) -> dt.datetime | None:
    try:
        value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value


def is_stale(last_at: str | None, now: dt.datetime) -> bool:
    at = _parse_at(last_at or "")
    if at is None:
        return False
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now - at > dt.timedelta(days=STALE_DAYS)


def _last_at(events, fallback: str) -> str:
    return events[-1].at if events else fallback


def _event_line(ev) -> str:
    d = ev.data or {}
    what = ev.kind
    if ev.kind in (
        "value_set",
        "value_changed",
        "value_confirmed",
        "pending",
        "skipped",
    ):
        what = f"{ev.kind} {d.get('path', '')}".strip()
    elif ev.kind == "value_cleared":
        what = f"value_cleared {d.get('path', '')}".strip()
    elif ev.kind == "turn":
        what = f"turn {d.get('n')} ({d.get('lines', 0)} lines)"
    elif ev.kind in ("gate_opened", "gate_closed", "invalidated"):
        what = f"{ev.kind} {', '.join(d.get('fields', []))}"
    elif ev.kind == "undo":
        what = f"undo of turn {d.get('undone_turn')}"
    elif ev.kind in ("item_added", "item_removed"):
        what = f"{ev.kind} {d.get('path') or d.get('list', '')}".strip()
    return f"{ev.at} {what}"


def resume_card(paths, job, compiled, view, *, command: str, changed=None) -> Response:
    """``status <job>`` / ``resume``: the state line, the template, progress,
    the index, unconfirmed values, the last three events and the two-line
    reminder (DESIGN.md §10.5; at most 400 tokens, the formatter shrinks)."""
    from coquill_engine.commands.setvals import job_response
    from coquill_engine.schema.job import ValueState
    from coquill_engine.schema.response import ResumeCard

    resp = job_response(command, paths, job, view, asks=False, review=False)
    resp.hidden = []
    unconfirmed = [
        name for name, e in job.scalars.items() if e.state is ValueState.NEEDS_CONFIRM
    ]
    for name, rows in job.lists.items():
        for i, item in enumerate(rows, start=1):
            for attr, e in item.fields.items():
                if e.state is ValueState.NEEDS_CONFIRM:
                    unconfirmed.append(f"{name}[{i}].{attr}")
    if len(unconfirmed) > UNCONFIRMED_MAX:  # payload lines are not shrunk
        more = len(unconfirmed) - UNCONFIRMED_MAX
        unconfirmed = unconfirmed[:UNCONFIRMED_MAX] + [
            f"+{more} more (status {job.job_id} --table 1)"
        ]
    display = compiled.overlay.display_name or job.pack
    resp.payload = ResumeCard(
        template=f'{job.pack} "{display}" v{job.version}',
        template_status=compiled.overlay.status.value,
        unconfirmed=unconfirmed,
        last_events=[_event_line(e) for e in job.events[-3:]],
        reminder=list(REMINDER),
    )
    if changed is not None:
        resp.findings.append(changed)
    if not resp.outputs and job.outputs:  # a done job's files (latest version)
        from coquill_engine.schema.response import OutputInfo

        latest = max(o.version for o in job.outputs)
        resp.outputs = [
            OutputInfo(o.kind, o.path, o.draft)
            for o in job.outputs
            if o.version == latest
        ]
    if not paths.connected:  # scratch: status <job> always hands the file over
        from coquill_engine.paths import job_file

        resp.deliver = str(job_file(paths, job.job_id))
    return resp


def _job_status(args, ctx, paths) -> Response:
    from coquill_engine.commands.setvals import (
        compile_for_job,
        job_response,
        today_str,
    )
    from coquill_engine.job import state, store

    job = store.load(paths, args.job)
    _pack, compiled, changed = compile_for_job(paths, job)
    today = today_str(compiled)
    view = state.view(job, compiled, today=today)
    if getattr(args, "fields", None) is not None:
        from coquill_engine.protocol.text import index_pages
        from coquill_engine.schema.response import FieldIndex

        resp = job_response("status", paths, job, view, asks=False, review=False)
        resp.hidden = []
        pages = index_pages(list(view.index.entries))
        n = min(max(args.fields, 1), len(pages))
        resp.index = FieldIndex(entries=pages[n - 1], page=n, pages=len(pages))
        if changed is not None:
            resp.findings.append(changed)
        return resp
    if args.table is not None:
        resp = job_response("status", paths, job, view, asks=False, review=False)
        resp.index = None
        resp.hidden = []
        resp.review = state.review_table(job, compiled, page=args.table)
        if changed is not None:
            resp.findings.append(changed)
        return resp
    return resume_card(paths, job, compiled, view, command="status", changed=changed)


def _damaged(paths) -> list[tuple[str, str]]:
    """(path, reason) for each job file in ``output/`` that does not load."""
    import os

    from coquill_engine.errors import CoquillError
    from coquill_engine.job import store
    from coquill_engine.paths import classify_id, job_file

    out: list[tuple[str, str]] = []
    if not paths.output.is_dir():
        return out
    for name in sorted(os.listdir(paths.output)):
        if classify_id(name) != "job" or not job_file(paths, name).is_file():
            continue
        try:
            store.load(paths, name)
        except CoquillError as exc:
            out.append((str(job_file(paths, name)), exc.message))
    return out


def _progress(paths, job) -> str:
    from coquill_engine.commands.setvals import compile_for_job, today_str
    from coquill_engine.errors import CoquillError
    from coquill_engine.job import state

    try:
        _pack, compiled, _changed = compile_for_job(paths, job)
        p = state.view(job, compiled, today=today_str(compiled)).progress
    except CoquillError:
        return "template not found"
    if p is None:
        return "-"
    text = f"{p.required_filled}/{p.required_total}"
    if p.pending:
        text += f" ({p.pending} pending)"
    return text


def _list(ctx, paths) -> Response:
    from coquill_engine.job import store
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import (
        DamagedFile,
        JobSummary,
        State,
        StatusList,
        WorkspaceSummary,
    )

    payload = StatusList()
    for job in store.list_jobs(paths):
        last = _last_at(job.events, job.updated_at)
        stale = is_stale(last, ctx.now)
        if job.status.value not in ("collecting", "review") and not stale:
            continue
        payload.jobs.append(
            JobSummary(
                job=job.job_id,
                pack=job.pack,
                status=job.status.value,
                progress=_progress(paths, job),
                last_activity=last,
                stale=stale,
            )
        )
    try:
        from coquill_engine.authoring import workspace as ws_mod

        workspaces = ws_mod.list_workspaces(paths)
    except Exception:  # noqa: BLE001 - authoring is another package; never fail status
        workspaces = []
    for ws in workspaces:
        last = _last_at(ws.events, ws.updated_at)
        try:
            stage = ws_mod.stage_reached(ws) or ws.entry
        except Exception:  # noqa: BLE001
            stage = ws.entry
        payload.workspaces.append(
            WorkspaceSummary(
                workspace=ws.workspace,
                stage=str(stage),
                last_activity=last,
                stale=is_stale(last, ctx.now),
            )
        )
    resp = Response(
        state=State.INFO, mode=Mode.INTERVIEW, command="status", payload=payload
    )
    payload.damaged = [DamagedFile(path=p, reason=r) for p, r in _damaged(paths)]
    return resp


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import require_paths

    paths = require_paths(ctx)
    if args.job:
        return _job_status(args, ctx, paths)
    return _list(ctx, paths)
