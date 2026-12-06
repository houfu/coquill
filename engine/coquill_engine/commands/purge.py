"""``purge`` (admin mode). Owner: WP-L.

``purge <job|workspace> [--yes]``: without --yes lists what would be removed (ENG-21).

The store's ``purge`` does the work and the refusals (not an id, missing,
not one of CoQuill's folders, locked). A job folder a killed ``start`` or
``fill`` left without a job file is purged like any other (DESIGN.md §9.8). Each file is an ``outputs:`` line of
kind ``removed`` (``--yes``) or ``would_remove``.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import CheckResult, OutputInfo, Response, State


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.finish import rel, require_paths
    from coquill_engine.job import store

    paths = require_paths(ctx)
    really = bool(args.yes)
    listed = store.purge(paths, args.target, dry_run=not really)
    kind = "removed" if really else "would_remove"
    outputs = [OutputInfo(kind, rel(paths, p)) for p in listed]
    summary = (
        f"{args.target}: {len(listed)} path(s) removed"
        if really
        else f"{args.target}: {len(listed)} path(s) would be removed; "
        f"run purge {args.target} --yes to delete them"
    )
    return Response(
        state=State.INFO,
        mode=Mode.ADMIN,
        command="purge",
        outputs=outputs,
        checks=[CheckResult("purge", "ok" if really else "skip", summary)],
    )
