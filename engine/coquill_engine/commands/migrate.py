"""``migrate`` (admin mode). Owner: WP-K.

``migrate <pack> [--write] [--typed]``: dry run prints the overlay (ENG-11).

As built: the pack is a folder name in the template search path or a path.
The overlay text travels in ``payload`` (``{"overlay", "notes", "written"}``;
the text formatter prints payloads it does not know as one JSON line), each
note is a ``checks`` line, and a written file is an ``outputs`` line. Exit 0;
6 no pack / no config.yaml; 12 coquill.yaml already exists; 9 for a pack v4
cannot read (v3 Markdown/HTML: PCK003, which names the file).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.response import Response


def find_pack(target: str, ctx: RunContext) -> Path:
    """A pack folder by path (project root first) or by name in the search
    path. TemplateNotFound otherwise."""
    from coquill_engine.errors import TemplateNotFound

    p = Path(target).expanduser()
    candidates = []
    if ctx.paths is not None and not p.is_absolute():
        candidates.append(ctx.paths.root / p)
    candidates.append(p)
    for c in candidates:
        if c.is_dir():
            return c
    if ctx.paths is not None and "/" not in target and "\\" not in target:
        for d in ctx.paths.template_search:
            cand = Path(d) / target
            if cand.is_dir():
                return cand
    raise TemplateNotFound(
        f"no template pack {target}",
        hint="Give a pack folder name in templates/, or a path to the pack folder.",
        details={"name": target},
    )


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import CheckResult, OutputInfo, State
    from coquill_engine.upgrade.migrate import migrate

    pack_dir = find_pack(args.pack, ctx)
    write = bool(getattr(args, "write", False))
    text, notes = migrate(pack_dir, write=write, typed=bool(args.typed))
    target = pack_dir / "coquill.yaml"
    checks = [CheckResult(name="migrate", status="warn", detail=n) for n in notes]
    outputs = []
    if write:
        outputs.append(OutputInfo(kind="overlay", path=str(target)))
    else:
        checks.append(
            CheckResult(
                name="migrate",
                status="skip",
                detail="dry run: nothing written; run with --write to create "
                "coquill.yaml",
            )
        )
    return Response(
        state=State.INFO,
        mode=Mode.ADMIN,
        command="migrate",
        exit_code=0,
        checks=checks,
        outputs=outputs,
        payload={
            "overlay": text,
            "notes": notes,
            "written": str(target) if write else None,
        },
    )
