"""``batch`` (interview mode). Owner: WP-L.

``batch <template> --rows FILE.csv [--map FILE.yaml] [--draft]``: one unattended job per CSV row (UTF-8, header row; list columns ``list[1].attr``). Payload BatchSummary. Exit 0 all rendered / 3 any incomplete.

Each row is a ``fill`` (GEN-11, DESIGN.md §15.8): the row's cells become an
answers mapping (an empty cell is no answer), with source ``answers`` and ref
``<file>:<row>`` (row 2 is the first data row, as a spreadsheet numbers it).
A row with gaps is listed and not rendered; the other rows still render. The
pack is compiled once. A row is ``ok`` only when every line was applied and
every check is ok; otherwise ``warn``, with its lines and checks carried
under the row (``row N <path>``). A row whose cell count differs from the
header's fails, naming both counts; a header naming one field twice refuses
the file (DESIGN.md §21, RV2, RV8). ``--map`` is a YAML mapping ``column: field`` (or
``column: list[1].attr``) for headers that are not field names; unmapped
columns keep their header as the field name.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
from pathlib import Path
from typing import Any

from coquill_engine.context import RunContext
from coquill_engine.errors import CoquillError, FileMissing, InputRefused
from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import (
    BatchSummary,
    CheckResult,
    Gap,
    LineResult,
    OutputInfo,
    Response,
    State,
)

_ITEM = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\[([0-9]+)\]\.([A-Za-z_][A-Za-z0-9_]*)$")


def read_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    path = Path(path)
    if not path.is_file():
        raise FileMissing(f"rows file not found: {path}", details={"path": str(path)})
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputRefused(
            f"{path.name} is not UTF-8 (byte {exc.start})",
            hint="save the spreadsheet as CSV UTF-8",
        ) from None
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = [r for r in reader]
    if not rows:
        raise InputRefused(f"{path.name} is empty; it needs a header row")
    header = [h.strip() for h in rows[0]]
    return header, rows[1:]


def read_map(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    from coquill_engine import yamlio

    path = Path(path)
    if not path.is_file():
        raise FileMissing(f"map file not found: {path}", details={"path": str(path)})
    data = yamlio.load(path.read_text(encoding="utf-8-sig"), where=path.name) or {}
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise InputRefused(f"{path.name} must map column names to field names")
    return {str(k): v for k, v in data.items()}


def check_header(header: list[str], mapping: dict[str, str], name: str) -> None:
    """A header naming one field twice (directly or through ``--map``)
    refuses the file (DESIGN.md §21, RV8)."""
    seen: dict[str, str] = {}
    for col in header:
        if not col:
            continue
        target = mapping.get(col, col)
        if target in seen:
            raise InputRefused(
                f"{name}: the header names {target} twice "
                f"(columns {seen[target]!r} and {col!r}); nothing was filled",
                hint="keep one column per field",
            )
        seen[target] = col


def row_answers(header: list[str], cells: list[str], mapping: dict[str, str]) -> dict:
    """Cells of one row as an answers mapping (lists as lists of mappings,
    in item order). The caller has checked the cell count."""
    answers: dict[str, Any] = {}
    items: dict[str, dict[int, dict[str, str]]] = {}
    for col, cell in zip(header, cells):
        if cell is None or cell.strip() == "":
            continue
        target = mapping.get(col, col)
        m = _ITEM.match(target)
        if m:
            name, idx, attr = m.group(1), int(m.group(2)), m.group(3)
            items.setdefault(name, {}).setdefault(idx, {})[attr] = cell
        else:
            answers[target] = cell
    for name, rows in items.items():
        answers[name] = [rows[i] for i in sorted(rows)]
    return answers


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.fill import fill_job
    from coquill_engine.commands.finish import require_paths
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.takein import require_fields, resolve_template

    paths = require_paths(ctx)
    rows_path = Path(args.rows)
    header, rows = read_rows(rows_path)
    mapping = read_map(Path(args.map) if args.map else None)
    check_header(header, mapping, rows_path.name)
    pack = resolve_template(args.template, paths)
    compiled = compile_pack(pack)
    require_fields(pack, compiled)

    summary = BatchSummary(rows=0, rendered=0, incomplete=0, failed=0)
    gaps: list[Gap] = []
    outputs: list[OutputInfo] = []
    checks: list[CheckResult] = []
    lines: list[LineResult] = []
    findings: list = []
    for number, cells in enumerate(rows, start=2):
        if not any((c or "").strip() for c in cells):
            continue  # a blank line in the spreadsheet
        summary.rows += 1
        label = f"row {number}"
        if len(cells) != len(header):  # RV8: never fill shifted columns
            summary.failed += 1
            checks.append(
                CheckResult(
                    label,
                    "fail",
                    f"{len(cells)} cells, but the header has {len(header)} "
                    "(an unquoted comma?); nothing was filled",
                )
            )
            continue
        answers = row_answers(header, cells, mapping)
        try:
            resp = fill_job(
                paths,
                pack,
                compiled,
                answers,
                ref=f"{rows_path.name}:{number}",
                command="batch",
                draft=bool(args.draft),
                pdf=not args.no_pdf,
            )
        except CoquillError as exc:
            summary.failed += 1
            checks.append(CheckResult(label, "fail", f"{exc.code}: {exc.message}"))
            continue
        if resp.job:
            summary.jobs.append(resp.job)
        for f in resp.findings:
            if f.code == "PCK007" and not any(x.code == "PCK007" for x in findings):
                findings.append(f)
        if resp.exit_code == 0:
            summary.rendered += 1
            outputs.extend(resp.outputs)
            # RV2: ok only when every line applied and every check is ok (a
            # pdf skipped on --no-pdf is what was asked, not a problem)
            bad_lines = [r for r in resp.lines if r.status != "accepted"]
            bad_checks = [c for c in resp.checks if c.status not in ("ok", "skip")]
            for r in bad_lines:
                lines.append(
                    LineResult(
                        r.lineno,
                        f"{label} {r.path}",
                        r.status,
                        r.display,
                        r.entered,
                        r.reason,
                        list(r.suggestions),
                    )
                )
            for c in bad_checks:
                checks.append(CheckResult(f"{label} {c.name}", c.status, c.detail))
            if bad_lines or bad_checks:
                what = []
                if bad_lines:
                    what.append(f"{len(bad_lines)} line(s) not applied")
                if bad_checks:
                    what.append(f"{len(bad_checks)} check(s) not ok")
                checks.append(
                    CheckResult(label, "warn", f"{resp.job}: " + "; ".join(what))
                )
            else:
                checks.append(CheckResult(label, "ok", resp.job))
        else:
            summary.incomplete += 1
            for g in resp.gaps:
                gaps.append(Gap(f"{label} {g.field}", g.reason, g.detail))
            checks.append(
                CheckResult(label, "fail", f"{resp.job}: {len(resp.gaps)} gap(s)")
            )
    exit_code = 0 if summary.rendered == summary.rows else 3
    return Response(
        state=State.INFO,
        mode=Mode.INTERVIEW,
        command="batch",
        exit_code=exit_code,
        gaps=gaps,
        outputs=outputs,
        checks=checks,
        lines=lines,
        findings=findings,
        payload=summary,
    )
