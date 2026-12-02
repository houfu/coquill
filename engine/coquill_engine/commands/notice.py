"""``notice`` (admin mode). Owner: WP-D.

``notice [--role lawyer|supervised|self]``: without --role prints the notice; with it records the acknowledgement (GEN-16).

With ``--role`` the acknowledgement (role, date, notice version) is written to
``<root>/.coquill/notice.json``; jobs copy it into ``JobFile.notice`` on their
next call, so in a scratch folder it travels inside the job file. The
response prints the notice in the role's wording, a ``checks:`` line with the
role and date, and the file in ``outputs:``.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.setvals import now_iso, require_paths
    from coquill_engine.job import notices
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import CheckResult, OutputInfo, State

    paths = require_paths(ctx)
    resp = Response(state=State.INFO, mode=Mode.ADMIN, command="notice")
    if args.role:
        ack = notices.record_ack(paths, args.role, at=now_iso(ctx))
        resp.notice = notices.notice_text(ack.role)
        resp.checks.append(
            CheckResult(
                name="notice",
                status="ok",
                detail=f"acknowledged as {ack.role} on {ack.at[:10]}",
            )
        )
        resp.outputs.append(
            OutputInfo(kind="notice", path=str(paths.state / notices.NOTICE_FILE))
        )
        return resp
    ack = notices.current_ack(paths)
    resp.notice = notices.notice_text(ack.role if ack else None)
    if ack is not None:
        resp.checks.append(
            CheckResult(
                name="notice",
                status="ok",
                detail=f"acknowledged as {ack.role} on {ack.at[:10]}",
            )
        )
    return resp
