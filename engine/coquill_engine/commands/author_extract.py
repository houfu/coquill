"""``author extract`` (author mode). Owner: WP-G.

``author extract author/<pack>``: S1 for every source.

As built: needs S0 done (a blocked or stale S0 is StateConflict, exit 12);
extracts every source that was not refused into ``extract/<source_id>.json``
and marks S1 done. Re-running with unchanged sources rewrites nothing and
leaves later stages as they were. Exit 10 when lxml is missing.
"""

from __future__ import annotations

import argparse

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.authoring import extract as extract_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.commands.author_intake import now_iso
    from coquill_engine.errors import UsageError
    from coquill_engine.schema.authoring import StageReport
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import State

    if ctx.paths is None:
        raise UsageError("no project folder; pass --project DIR")
    now = now_iso(ctx)
    with wsmod.open_workspace(
        ctx.paths, args.workspace, command="author extract"
    ) as ws:
        record = ws.record
        wsmod.require_ready(record, "S1")
        table = [["source", "paragraphs", "brackets", "other signals", "defined terms"]]
        files = []
        summary = []
        inputs = {}
        for src in record.sources:
            if src.refused:
                summary.append(f"{src.source_id}: refused at intake; not extracted")
                continue
            model = extract_mod.extract(ws, src.source_id)
            inputs[src.source_id] = src.sha256
            shapes: dict[str, int] = {}
            kinds: dict[str, int] = {}
            for p in model.paragraphs:
                for s in p.signals:
                    if s.kind == "bracket":
                        shapes[s.shape or "unknown"] = (
                            shapes.get(s.shape or "unknown", 0) + 1
                        )
                    else:
                        kinds[s.kind] = kinds.get(s.kind, 0) + 1
            table.append(
                [
                    src.source_id,
                    str(len(model.paragraphs)),
                    ", ".join(f"{k} {shapes[k]}" for k in sorted(shapes)) or "none",
                    ", ".join(f"{k} {kinds[k]}" for k in sorted(kinds)) or "none",
                    str(len(model.defined_terms)),
                ]
            )
            files.append(f"extract/{src.source_id}.json")
        inputs["_extract_version"] = extract_mod.EXTRACT_VERSION
        wsmod.mark_stage(
            record, "S1", "done", now=now, inputs_sha256=wsmod.sha256_json(inputs)
        )
        summary.insert(0, f"next: `author propose {record.workspace}`")
        report = StageReport(
            stage="S1", status="done", summary=summary, table=table, files=files
        )
        wsmod.save(ctx.paths, ws)
    return Response(
        state=State.AUTHORING,
        mode=Mode.AUTHOR,
        command="author extract",
        workspace=args.workspace,
        payload=report,
    )
