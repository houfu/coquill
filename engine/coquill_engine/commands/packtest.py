"""``test`` (admin mode). Owner: WP-K.

``test <pack>``: run the pack's regression tests. Exit 0 / 11 on any mismatch.

As built: one ``checks`` line per case (``<pack>/<case> ok|fail: <why>``)
and the diff of a failed case in ``payload`` (``{"results": {pack: [{name,
passed, diff}]}}``). The target may also be a templates folder (a folder of
packs): then every pack in it is run, which with ``lint templates --all`` is
the AUT-12 library workflow (cli.py has no ``--all`` for ``test``; see the
WP-K report). A pack with no ``tests/`` is a ``skip`` line, not a failure.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def _is_library(folder: Path) -> bool:
    from coquill_engine.template.pack import TEMPLATE_SUFFIXES

    files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")]
    has_template = any(p.suffix.lower() in TEMPLATE_SUFFIXES for p in files)
    subdirs = [p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")]
    return not has_template and any(
        p.name not in ("tests", "versions") for p in subdirs
    )


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import packtest
    from coquill_engine.commands.migrate import find_pack
    from coquill_engine.errors import ExitCode
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import CheckResult, State

    folder = find_pack(args.pack, ctx)
    if _is_library(folder):
        results = packtest.run_library_tests(folder)
    else:
        results = {folder.name: packtest.run_pack_tests(folder)}
    checks: list[CheckResult] = []
    failed = False
    for pack, rows in results.items():
        if not rows:
            checks.append(
                CheckResult(name=pack, status="skip", detail="no tests/ cases")
            )
        for r in rows:
            failed = failed or not r.passed
            first = r.diff.splitlines()[0] if r.diff else None
            checks.append(
                CheckResult(
                    name=f"{pack}/{r.name}",
                    status="ok" if r.passed else "fail",
                    detail=None if r.passed else first,
                )
            )
    return Response(
        state=State.INFO,
        mode=Mode.ADMIN,
        command="test",
        exit_code=int(ExitCode.RENDER_FAILED if failed else ExitCode.OK),
        checks=checks,
        payload={
            "results": {
                pack: [
                    {"name": r.name, "passed": r.passed, "diff": r.diff} for r in rows
                ]
                for pack, rows in results.items()
            }
        },
    )
