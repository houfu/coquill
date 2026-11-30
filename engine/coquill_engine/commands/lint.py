"""``lint`` (admin mode). Owner: WP-B.

``lint <pack|dir> [--all]``: payload LintReport (or a list with --all). Exit 0 / 9 when any error.

The target is a path to a pack folder, or a pack folder name looked up in the
project's template search path. The findings travel in the payload only (the
text formatter prints them under ``pack:``), so ``Response.findings`` stays
empty and nothing is printed twice. With ``--all`` each pack also gets one
``checks:`` line (``<pack> error|warning|ok``).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.errors import ExitCode, NotFound, TemplateNotFound
from coquill_engine.schema.common import Mode, Severity
from coquill_engine.schema.lint import LintReport
from coquill_engine.schema.response import CheckResult, Response, State


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.lint import runner

    root = ctx.paths.root if ctx.paths is not None else None
    if getattr(args, "all", False):
        folder = _as_dir(args.target, ctx)
        if folder is None:
            raise NotFound(
                f"no folder {args.target}",
                hint="Give the templates folder, e.g. `lint templates --all`.",
            )
        reports = runner.lint_library(folder)
        return _response(reports, [_check(r) for r in reports])
    pack_dir = _find_pack(args.target, ctx)
    report = runner.lint_pack(pack_dir, project_root=root)
    return _response(report, [])


def _response(payload, checks: list[CheckResult]) -> Response:
    reports = payload if isinstance(payload, list) else [payload]
    failed = any(r.errors for r in reports)
    return Response(
        state=State.INFO,
        mode=Mode.ADMIN,
        command="lint",
        exit_code=int(ExitCode.TEMPLATE_INVALID if failed else ExitCode.OK),
        checks=checks,
        payload=payload,
    )


def _check(r: LintReport) -> CheckResult:
    errors = len(r.errors)
    warnings = sum(1 for f in r.findings if f.severity is Severity.WARNING)
    status = "error" if errors else ("warning" if warnings else "ok")
    detail = f"{errors} errors, {warnings} warnings, {len(r.findings)} findings"
    return CheckResult(name=r.pack, status=status, detail=detail)


def _as_dir(target: str, ctx: RunContext) -> Path | None:
    """A relative path is read against the project root first, then the cwd."""
    p = Path(target)
    if ctx.paths is not None and not p.is_absolute():
        q = ctx.paths.root / p
        if q.is_dir():
            return q
    return p if p.is_dir() else None


def _find_pack(target: str, ctx: RunContext) -> Path:
    p = _as_dir(target, ctx)
    if p is not None:
        return p
    if ctx.paths is not None and "/" not in target and "\\" not in target:
        for d in ctx.paths.template_search:
            cand = Path(d) / target
            if cand.is_dir():
                return cand
    raise TemplateNotFound(
        f"no template pack {target}",
        hint="Give a pack folder name in templates/, or a path to the pack folder.",
    )
