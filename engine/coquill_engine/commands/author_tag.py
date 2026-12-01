"""``author tag`` (author mode). Owner: WP-I.

``author tag author/<pack>``: S4 tag + invariant check. Exit 13 on refusal or failed check.

As built: needs S0-S3 done and ``plan.json``. Tags a copy of
``sources/<base_source_id>.docx`` into ``build/template.docx`` (the source is
never written, AUT-9), runs the invariant check, writes
``build/invariant.json`` and marks S4 done; a refusal or a failed check marks
S4 blocked, saves, and exits 13 naming the location and reason. The helpers
here are shared by ``author verify``, ``author redline`` and ``author accept``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response

PLAN_FILE = "plan.json"
TEMPLATE = "build/template.docx"
REDLINE = "build/redline.docx"
INVARIANT = "build/invariant.json"


def load_plan(ws):
    from coquill_engine.errors import StateConflict
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import TagPlan

    path = ws.dir / PLAN_FILE
    if not path.exists():
        raise StateConflict(
            "no plan.json: Gate 1 has not passed",
            hint=f"run `author decide {ws.id} --check`",
        )
    return loads(TagPlan, path.read_text(encoding="utf-8"))


def base_path(ws, plan) -> Path:
    from coquill_engine.errors import StateConflict

    path = ws.dir / "sources" / f"{plan.base_source_id}.docx"
    if not path.exists():
        raise StateConflict(f"the base source {plan.base_source_id} is missing")
    return path


def write_report(ws, report) -> str:
    from coquill_engine import util
    from coquill_engine.schema._base import dumps

    path = ws.dir / INVARIANT
    path.parent.mkdir(parents=True, exist_ok=True)
    util.atomic_write(path, dumps(report).encode("utf-8"))
    return INVARIANT


def check_table(report) -> list[list[str]]:
    rows = [["check", "part", "status", "detail"]]
    for c in report.checks:
        if c.status == "PASS" and c.part not in (None, "word/document.xml"):
            continue
        rows.append([c.name, c.part or "package", c.status, c.detail or ""])
    return rows


def report_lines(report) -> list[str]:
    lines = [f"invariant: {report.result}"]
    for u in report.unplanned[:8]:
        where = u.get("part") or ""
        if u.get("paragraph") is not None:
            where += f" ¶{u['paragraph']}"
        lines.append(
            f"unplanned ({u['check']}): {where} {u.get('kind') or ''}".rstrip()
        )
    if report.missing:
        lines.append("missing plan rows: " + ", ".join(report.missing))
    return lines


def _short(value, n: int = 60) -> str:
    text = str(value if value is not None else "")
    text = text.replace("\n", " / ")
    return text if len(text) <= n else text[: n - 1] + "…"


def _around_difference(a: str, b: str) -> tuple[str, str]:
    """Both strings cut to a window starting shortly before they differ."""
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    start = max(0, i - 20)
    if start == 0:
        return a, b
    return "…" + a[start:], "…" + b[start:]


def paragraph_label(plan, part: str | None, index) -> str:
    if part is None:
        return "package"
    if index is None:
        return part
    stem = part.rsplit("/", 1)[-1].removesuffix(".xml")
    story = "body" if stem == "document" else stem
    return "%s/%s/%04d" % (plan.base_source_id, story, int(index))


def invariant_failure(report, plan, what: str, limit: int = 6):
    """InvariantFailed whose message says where (AUT-6): each failed check
    with its part, paragraph id, expected and found; capped, then the file."""
    from coquill_engine.errors import InvariantFailed

    lines = []
    for u in report.unplanned:
        where = paragraph_label(plan, u.get("part"), u.get("paragraph"))
        bits = ["%s at %s" % (u["check"], where)]
        if u.get("kind"):
            bits.append(str(u["kind"]))
        exp, got = u.get("expected"), u.get("found")
        if isinstance(exp, str) and isinstance(got, str):
            exp, got = _around_difference(exp, got)
        if "expected" in u:
            bits.append("expected %r" % _short(exp))
        if "found" in u:
            bits.append("found %r" % _short(got))
        lines.append("; ".join(bits))
    for row in report.missing:
        lines.append("plan row %s not found in the template" % row)
    if not lines:
        lines = [
            "%s (%s): %s" % (c.name, c.part or "package", c.detail or "")
            for c in report.checks
            if c.status == "FAIL"
        ]
    shown = lines[:limit]
    more = len(lines) - len(shown)
    message = "%s fails the invariant check:\n  %s" % (what, "\n  ".join(shown))
    if more:
        message += "\n  (+%d more in %s)" % (more, INVARIANT)
    return InvariantFailed(
        message,
        hint="the full report is %s" % INVARIANT,
        details={
            "failed": [c.name for c in report.checks if c.status == "FAIL"],
            "missing": report.missing,
            "unplanned": report.unplanned[:10],
        },
    )


def verify_gate1(ws) -> None:
    """Refuse a plan.json that is not the plan Gate 1 wrote (package H)."""
    from coquill_engine.authoring import proposal

    proposal.verify_plan(ws)


def response(command: str, ws_id: str, stage_report, exit_code: int = 0) -> Response:
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State

    return Response(
        state=State.AUTHORING,
        mode=Mode.AUTHOR,
        command=command,
        workspace=ws_id,
        payload=stage_report,
        exit_code=exit_code,
    )


def inputs_hash(plan, base: Path, out: Path) -> str:
    from coquill_engine.authoring import tagger
    from coquill_engine.authoring.invariant import plan_sha256

    return (
        tagger.sha256_file(base)[:32]
        + plan_sha256(plan)[:16]
        + tagger.sha256_file(out)[:16]
    )


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import invariant, tagger
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import TagRefused, UsageError
    from coquill_engine.schema.authoring import StageReport

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    now = now_iso(ctx)
    failure: Exception | None = None
    with wsmod.open_workspace(ctx.paths, args.workspace, command="author tag") as ws:
        wsmod.require_ready(ws.record, "S4")
        verify_gate1(ws)
        plan = load_plan(ws)
        base = base_path(ws, plan)
        out = ws.dir / TEMPLATE
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            results = tagger.apply_plan(base, plan, out)
        except TagRefused as exc:
            wsmod.mark_stage(ws.record, "S4", "blocked", now=now)
            ws.record.stages["S4"].note = exc.message
            wsmod.save(ctx.paths, ws)
            raise
        report = invariant.check(base, out, plan)
        files = [TEMPLATE, write_report(ws, report)]
        warnings = [f"{r.row_id}: {r.warning}" for r in results if r.warning]
        if report.result == "PASS":
            wsmod.mark_stage(
                ws.record,
                "S4",
                "done",
                now=now,
                inputs_sha256=inputs_hash(plan, base, out),
            )
            summary = [
                f"tagged {len(results)} plan entr{'y' if len(results) == 1 else 'ies'}",
                *report_lines(report),
                *warnings,
                f"next: `author enrich {ws.id}` (or `author redline {ws.id}` for a "
                "tracked-changes copy)",
            ]
            status = "done"
        else:
            wsmod.mark_stage(ws.record, "S4", "blocked", now=now)
            ws.record.stages["S4"].note = "invariant check failed"
            summary = report_lines(report)
            status = "blocked"
            failure = invariant_failure(report, plan, TEMPLATE)
        stage_report = StageReport(
            stage="S4",
            status=status,
            summary=summary,
            table=check_table(report),
            files=files,
        )
        wsmod.save(ctx.paths, ws)
    if failure is not None:
        raise failure
    return response("author tag", args.workspace, stage_report)
