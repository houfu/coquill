"""``fill`` (interview mode). Owner: WP-L.

``fill <template> --answers FILE [--draft] [--no-pdf]``: unattended (never asks, cannot sign off). Answers: YAML/JSON mapping; lists as lists of mappings. Exit 0 rendered / 3 incomplete (missing listed).

How (GEN-8, DESIGN.md §8.6): the answers file becomes one ``set`` body
(source ``answers``, ref = file name, no ``!turn``) applied by
``job.apply.apply_body``, so every value goes through ``parse_value`` exactly
as an interview answer would; the job is created ``unattended``; then the
finish pipeline of ``commands.finish`` runs. YAML is read with ``yamlio``
(every scalar a string). In JSON a non-string scalar is accepted only for a
field of the matching type (bool for boolean, integer or decimal for
number/money); anything else is a rejected line.

Nothing is guessed and nothing is dropped silently: a rejected answer (bad
value, unknown field) is a gap and stops the render, exactly like a missing
one; only an answer for a field that the job's final reachability leaves
out of the document is accepted as unused and reported as such ("not used
in this document"), decided from reachability, never from the wording of a
rejection (DESIGN.md §21, RV1). A refusal of the render (pending values,
gaps) comes back as gaps with exit 3, never as a rendered row. A value that
parses only with an assumption (``48,000`` with no currency) needs
confirming, which an unattended run cannot do: it is a gap.

The job is saved either way, so the answers are kept and the gaps can be
seen with ``status``. A job with no gaps is saved before the render and again
after it (DESIGN.md §9.8): a ``fill`` killed in between leaves an open
unattended job that ``status`` lists, ``finish`` completes and ``purge``
removes, never documents in a folder with no job file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from coquill_engine.context import RunContext
from coquill_engine.errors import CoquillError, FileMissing, InputRefused
from coquill_engine.schema.common import FieldType
from coquill_engine.schema.job import SourceKind, ValueSource
from coquill_engine.schema.response import Gap, LineResult, Response
from coquill_engine.schema.setinput import APPEND, LAST, SetBody, SetLine, ValuePath

UNUSED = "not used in this document"


def load_answers(path: Path) -> dict[str, Any]:
    """A JSON or YAML mapping. JSON keeps its scalar types (checked per field
    later); YAML goes through ``yamlio`` (strings only)."""
    path = Path(path)
    if not path.is_file():
        raise FileMissing(
            f"answers file not found: {path}", details={"path": str(path)}
        )
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputRefused(
            f"{path.name} is not UTF-8 (byte {exc.start})",
            hint="save the answers file as UTF-8",
        ) from None
    if path.suffix.lower() == ".json":
        from coquill_engine import yamlio

        try:
            data = yamlio.load_json(text, where=path.name, parse_float=Decimal)
        except json.JSONDecodeError as exc:
            raise InputRefused(f"{path.name} is not valid JSON: {exc}") from None
    else:
        from coquill_engine import yamlio

        from coquill_engine.errors import DuplicateKey

        try:
            data = yamlio.load(text, where=path.name)
        except DuplicateKey:
            raise
        except Exception as exc:  # noqa: BLE001 - any YAML error
            raise InputRefused(f"{path.name} is not valid YAML: {exc}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise InputRefused(
            f"{path.name} must hold a mapping of field names to answers",
            hint="e.g. client_name: Acme Pte. Ltd.",
        )
    return data


def _text_for(spec: Any, value: Any) -> tuple[str | None, str | None]:
    """(text for parse_value, rejection reason)."""
    if isinstance(value, str):
        return value, None
    ftype = spec.type if spec is not None else None
    if isinstance(value, bool):
        if ftype is FieldType.BOOLEAN:
            return ("yes" if value else "no"), None
        return None, "true/false is only an answer for a yes/no field"
    if isinstance(value, (int, Decimal, float)):
        if ftype in (FieldType.NUMBER, FieldType.MONEY):
            return str(value), None
        return None, "a bare number is only an answer for a number or money field"
    if isinstance(value, dict) and ftype is FieldType.MONEY:
        if set(value) == {"amount", "currency"}:
            return f"{value['currency']} {value['amount']}", None
    return None, f"a {type(value).__name__} is not an answer for this field"


def answers_body(
    answers: dict[str, Any], compiled: Any, ref: str
) -> tuple[SetBody, list[LineResult]]:
    """The answers as one ``set`` body (no turn) plus the lines refused here
    (wrong JSON type). ``None`` means "no answer" (left missing)."""
    src = ValueSource(SourceKind.ANSWERS, ref)
    lines: list[SetLine] = []
    refused: list[LineResult] = []
    n = 0

    def add(path: ValuePath, value: Any, spec: Any) -> None:
        nonlocal n
        n += 1
        text, why = _text_for(spec, value)
        if why is not None:
            refused.append(LineResult(n, path.text(), "rejected", reason=why))
            return
        lines.append(
            SetLine(
                lineno=n,
                kind="assign",
                path=path,
                value=text,
                source=ValueSource(src.kind, src.ref),
                raw=f"{path.text()}: {text}",
            )
        )

    for name, value in answers.items():
        name = str(name)
        if value is None:
            continue
        spec = compiled.fields.get(name)
        if spec is not None and spec.type is FieldType.LIST:
            if not isinstance(value, list):
                n += 1
                refused.append(
                    LineResult(
                        n, name, "rejected", reason="a list takes a list of items"
                    )
                )
                continue
            for row in value:
                if not isinstance(row, dict):
                    n += 1
                    refused.append(
                        LineResult(n, name, "rejected", reason="each item is a mapping")
                    )
                    continue
                first = True
                for attr, v in row.items():
                    if v is None:
                        continue
                    index = APPEND if first else LAST
                    add(
                        ValuePath(name, index, str(attr)),
                        v,
                        spec.item_fields.get(str(attr)),
                    )
                    first = False
            continue
        add(ValuePath(name), value, spec)
    sha = hashlib.sha256(
        json.dumps(answers, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).hexdigest()
    body = SetBody(turn=None, lines=lines, body_sha256=sha, transport="file")
    body.empty = not lines
    return body, refused


_PATH = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)(?:\[(\+|-1|[0-9]+)\])?(?:\.([A-Za-z_][A-Za-z0-9_]*))?"
)


def unused(path: str, compiled: Any, res: Any) -> bool:
    """Is the field of ``path`` left out of this document by the job's
    *final* reachability (DESIGN.md §21, RV1)? Decided from ``res`` (one
    gate-mode resolve after the whole body was applied), never from the text
    of a rejection. An unknown field, an undecided gate or an item that
    cannot be told is not unused."""
    m = _PATH.fullmatch(path or "")
    if m is None or m.group(1) not in compiled.fields:
        return False
    name, index, attr = m.groups()
    if res.reach.get(name) == "false":
        return True
    if attr and index and index.isdigit():
        return res.item_reach.get(f"{name}[{index}].{attr}") == "false"
    return False


def line_gaps(lines: list[LineResult], job: Any, compiled: Any) -> list[Gap]:
    """Rejected answers are gaps (an answer given but unusable must not be
    dropped from the document silently), unless the job's final
    reachability leaves the field out of the document: those are reported
    as unused (their reason says so) and are not gaps."""
    from coquill_engine.render.context import resolve

    res = resolve(job, compiled, mode="gate")
    gaps = []
    for r in lines:
        if r.status != "rejected":
            continue
        if unused(r.path, compiled, res):
            if not (r.reason or "").startswith(UNUSED):
                r.reason = f"{UNUSED} (the other answers leave it out)"
            continue
        gaps.append(Gap(r.path, "missing", f"answer rejected: {r.reason}"))
    return gaps


def new_unattended_job(paths: Any, pack: Any, compiled: Any) -> Any:
    from coquill_engine import ENGINE_VERSION
    from coquill_engine.job import store
    from coquill_engine.render.context import today_for

    job = store.create(paths, pack=pack.name, today=today_for(compiled).isoformat())
    job.pack_dir = str(pack.dir)
    job.template_sha256 = compiled.template.sha256
    job.overlay_sha256 = compiled.overlay.sha256
    job.compiled_cache_key = compiled.cache_key
    job.template_status = compiled.overlay.status.value
    job.review_required = bool(compiled.overlay.review_required)
    job.engine_version = ENGINE_VERSION
    job.unattended = True
    for f in compiled.findings:
        if f.code == "OVL005":
            job.warnings.append(f)
    status = compiled.overlay.status.value
    if status != "ready":
        from coquill_engine.lint.registry import make

        # GEN-5: an unattended run cannot ask, so it warns and the record keeps it
        job.warnings.append(
            make("PCK007", subject=pack.name, pack=pack.name, status=status)
        )
    return job


def fill_job(
    paths: Any,
    pack: Any,
    compiled: Any,
    answers: dict[str, Any],
    *,
    ref: str,
    command: str,
    draft: bool,
    pdf: bool,
) -> Response:
    """Create, apply, render (when complete) and save one unattended job. A
    complete job is saved twice: before the render and after it."""
    from coquill_engine import paths as P
    from coquill_engine import util
    from coquill_engine.commands.finish import deliver, finish_job, job_state
    from coquill_engine.job import store
    from coquill_engine.job.apply import apply_body
    from coquill_engine.render.context import today_for
    from coquill_engine.schema.common import Mode

    job = new_unattended_job(paths, pack, compiled)
    with util.FileLock(P.job_file(paths, job.job_id), command=command):
        try:
            body, refused = answers_body(answers, compiled, ref)
            outcome = apply_body(
                job,
                compiled,
                body,
                now=util.utc_now_iso(),
                today=today_for(compiled).isoformat(),
            )
            lines = sorted(outcome.lines + refused, key=lambda r: r.lineno)
            gaps = line_gaps(lines, job, compiled)
            if gaps:
                from coquill_engine.render.checks import completeness

                seen = {g.field for g in gaps}
                gaps += [
                    g
                    for g in completeness(job, compiled, draft=draft)
                    if g.field not in seen
                ]
                resp = Response(
                    state=job_state(job),
                    mode=Mode.INTERVIEW,
                    command=command,
                    exit_code=3,
                    job=job.job_id,
                    gaps=gaps,
                    findings=list(job.warnings),
                    deliver=deliver(paths, job),
                )
            else:
                # Saved before the render (DESIGN.md §9.8): a kill from here on
                # leaves a job `status` lists and `purge` takes, never
                # documents in a folder with no job file.
                store.save(paths, job)
                resp = finish_job(
                    paths, job, pack, compiled, command=command, draft=draft, pdf=pdf
                )
            resp.lines = [r for r in lines if r.status != "accepted"]
        except CoquillError:
            store.save(paths, job)
            raise
        store.save(paths, job)
    return resp


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine.commands.finish import require_paths
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.takein import require_fields, resolve_template

    paths = require_paths(ctx)
    answers_path = Path(args.answers)
    answers = load_answers(answers_path)
    pack = resolve_template(args.template, paths)
    compiled = compile_pack(pack)
    require_fields(pack, compiled)
    return fill_job(
        paths,
        pack,
        compiled,
        answers,
        ref=answers_path.name,
        command="fill",
        draft=bool(args.draft),
        pdf=not args.no_pdf,
    )
