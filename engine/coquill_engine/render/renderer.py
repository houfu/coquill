"""The finish pipeline (ENG-3, ENG-4, ENG-14, GEN-9). Owner: WP-C3.

Order (DESIGN.md §9.7): completeness -> rules -> build context -> strict
render (adapter, sandboxed env) -> scrub (ENG-18) -> structural + output
checks (ENG-17, ENG-4) -> text rendition -> review copy (if asked) -> PDF
(soft). Any failure leaves no output file (``.partial`` names, renamed at
the end). ``render_job`` never writes the record and never mutates the job:
the command appends events, sets status, calls ``render.record.write_record``,
then saves (DESIGN.md §9.7).

Files are built inside ``<job_dir>/.<stem>.partial/`` and moved into
``job_dir`` only when every check has passed; on any failure that folder is
removed, so the job folder is exactly as it was. The PDF is made from the
final ``<stem>.docx`` after the move (``word.pdf.convert`` names its output
after the docx), and its failure is a handoff, never an error.

What raises and what is returned:
* ``IncompleteError`` (exit 3) before anything is written: every
  completeness gap plus every failed ``error`` rule (reason ``rule``) and
  unacknowledged ``escalate`` rule (reason ``ack``); ``details["gaps"]``
  lists them all, ``details["findings"]`` the rule findings.
* ``RenderError`` family (exit 11): strict render failures (undefined value,
  sandbox), ``OutputCheckFailed`` (OUT001 leftover tag) and
  ``StructuralCheckFailed`` (OUT003-007, OUT009); ``details["findings"]``.
* Returned in ``RenderOutcome.findings``: warning rules (RUL001 warning),
  acknowledged escalations (RUL001 escalate, ``data.acknowledged``), OUT002
  and OUT008 warnings, and OUT010 (metadata left after the scrub; error
  severity: the output exists and the command decides).
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coquill_engine.errors import (
    CoquillError,
    IncompleteError,
    OutputCheckFailed,
    RenderError,
    StructuralCheckFailed,
)
from coquill_engine.schema.common import Severity
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.schema.job import JobFile, OutputRecord
from coquill_engine.schema.lint import Finding
from coquill_engine.schema.response import Gap, Handoff

DRAFT_SUFFIX = "_DRAFT"
_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')
_TAGLIKE = ("{{", "{%", "{#", "}}", "%}", "#}")


@dataclass
class RenderOutcome:
    outputs: list[OutputRecord] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    handoffs: list[Handoff] = field(default_factory=list)
    #: draft renders: the fields printed as ``[PENDING: …]`` (DESIGN §21,
    #: RV5). The command says so: ``checks: pending warn``, a job warning,
    #: ``pending_markers: true`` on the render event.
    pending: list[str] = field(default_factory=list)


def _requires_review(job: JobFile, compiled: CompiledTemplate) -> bool:
    return bool(job.review_required or compiled.overlay.review_required)


def _safe_stem(text: str) -> str:
    text = _UNSAFE.sub("_", text).strip().strip(".").strip()
    text = re.sub(r"\s+", " ", text)
    return text[:120].rstrip(". ")


def _naming(job: JobFile, compiled: CompiledTemplate) -> str | None:
    """The overlay pattern rendered over the gate context, or None when it
    reads a value that is not answered (or fails)."""
    if not compiled.naming:
        return None
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.render.context import resolve

    res = resolve(job, compiled, mode="gate")
    env = make_environment(purpose="render")
    try:
        tpl = env.from_string(
            "{% autoescape false %}" + compiled.naming + "{% endautoescape %}"
        )
        text = tpl.render(res.context)
    except Exception:  # noqa: BLE001 - unanswered name, bad value: use the id
        return None
    stem = _safe_stem(text)
    return stem or None


def output_stem(job: JobFile, compiled: CompiledTemplate) -> str:
    """Overlay ``naming`` rendered with the shared env (slug/iso filters),
    else the job id; ``_v<n>`` appended for version > 1; ``_DRAFT`` appended
    when the pack requires review and no sign-off exists (GEN-9)."""
    stem = _naming(job, compiled) or job.job_id
    if job.version > 1:
        stem += f"_v{job.version}"
    if _requires_review(job, compiled) and job.signoff is None:
        stem += DRAFT_SUFFIX
    return stem


def _literal_values(context: dict[str, Any]) -> list[str]:
    """Display strings of answers containing tag-like text (ENG-3): they
    render literally and must not count as leftover tags (OUT001)."""
    from coquill_engine.render.context import Item, item_fields
    from coquill_engine.values.display import TextValue, Value
    from coquill_engine.values.filters import FILTERS

    found: list[str] = []

    def forms(text: str) -> list[str]:
        """The text as printed and as each text filter can print it."""
        out = [text]
        for name in ("upper", "lower", "title", "capitalize", "trim"):
            try:
                out.append(str(FILTERS[name](TextValue(text))))
            except Exception:  # noqa: BLE001 - a filter that cannot apply
                continue
        return out

    def visit(v: Any) -> None:
        if isinstance(v, list):
            for x in v:
                visit(x)
            return
        if isinstance(v, Item):
            for x in item_fields(v).values():
                visit(x)
            return
        if isinstance(v, dict):
            for x in v.values():
                visit(x)
            return
        if isinstance(v, Value):
            text = v.display
        elif isinstance(v, TextValue):
            text = str.__str__(v)
        elif isinstance(v, str):
            text = v
        else:
            return
        if any(t in text for t in _TAGLIKE):
            for variant in forms(text):
                for piece in [variant] + variant.split("\n"):
                    if piece and piece not in found:
                        found.append(piece)

    visit(context)
    return found


def _sha(path: Path) -> str:
    from coquill_engine import util

    return util.sha256_file(path)


_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def _fix_zip_times(path: Path) -> None:
    """Give every entry of a freshly rendered package the fixed zip epoch.
    python-docx's save stamps entries with the wall clock, so the same job
    rendered twice would differ in bytes; the scrub keeps these times."""
    import zipfile

    tmp = path.with_name(path.name + ".times")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            zi = zipfile.ZipInfo(info.filename, date_time=_ZIP_EPOCH)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.create_system = info.create_system
            zout.writestr(zi, zin.read(info.filename))
    tmp.replace(path)


def _scrubbed(
    word_scrub: Any, raw: Path, out: Path, compiled: CompiledTemplate
) -> list[Finding]:
    result = word_scrub.scrub(
        raw,
        out,
        keep=list(compiled.scrub_keep),
        remove=list(compiled.scrub_remove),
        tagged_properties=list(compiled.tagged_properties),
    )
    # What the scrub reported (hidden text, alt text, hyperlink targets, ...)
    # or refused (a remote attached template) reaches the response as
    # findings, never dropped (DESIGN §21).
    from coquill_engine.lint.registry import make
    from coquill_engine.schema.common import SourceLocation, Story

    findings = list(
        word_scrub.verify_scrubbed(out, result, keep=list(compiled.scrub_keep))
    )
    seen = {(f.code, f.subject) for f in findings}
    for item, value in sorted(result.reported.items()):
        if ("DOC021", item) in seen:
            continue
        findings.append(
            make(
                "DOC021",
                location=SourceLocation(part="[package]", story=Story.OTHER),
                subject=item,
                item=item,
                value=str(value)[:120],
            )
        )
    for target in result.refused:
        findings.append(
            make(
                "DOC016",
                location=SourceLocation(part="word/settings.xml", story=Story.OTHER),
                subject=target,
                target=target,
            )
        )
    return findings


def _refuse_leaks(findings: list[Finding]) -> None:
    """OUT010 (metadata left after the scrub) is a render failure: exit 11,
    no output kept (DESIGN §21)."""
    from coquill_engine.schema._base import to_jsonable

    leaks = [f for f in findings if f.code == "OUT010"]
    if leaks:
        raise OutputCheckFailed(
            "metadata is left in the output after the scrub: "
            + "; ".join(f.message for f in leaks[:5]),
            details={"findings": [to_jsonable(f) for f in leaks]},
        )


def _check_failure(findings: list[Finding]) -> RenderError | None:
    from coquill_engine.schema._base import to_jsonable

    errors = [f for f in findings if f.severity is Severity.ERROR]
    if not errors:
        return None
    summary = "; ".join(f"{f.code} {f.message}" for f in errors[:5])
    details = {"findings": [to_jsonable(f) for f in errors]}
    if any(f.code in ("OUT001", "OUT002", "OUT008") for f in errors):
        return OutputCheckFailed(
            f"the output failed its checks: {summary}", details=details
        )
    return StructuralCheckFailed(
        f"the output failed its structural checks: {summary}", details=details
    )


def _render(adapter: Any, template, context, env, out, compiled) -> None:
    """``adapter.render``, with a comparison type error (money against a
    number, a date against text, two currencies) turned into a RenderError
    that names the fields and their types instead of Python's message."""
    try:
        adapter.render(template, context, env, out)
    except RenderError as exc:
        err = str(exc.details.get("error", ""))
        if not err.startswith("TypeError"):
            raise
        raise _comparison_error(compiled, context) from None


def _comparison_error(compiled: CompiledTemplate, context: dict) -> RenderError:
    from coquill_engine.expr.evaluate import LoopInfo, value

    def type_of(name: str, loops: dict[str, str]) -> str:
        head, _, attr = name.partition(".")
        if attr and head in loops:
            spec = compiled.fields.get(loops[head])
            ispec = spec.item_fields.get(attr) if spec else None
            return ispec.type.value if ispec else "unknown"
        if head in compiled.fields:
            return compiled.fields[head].type.value
        comp = compiled.computed.get(head)
        if comp is not None:
            return comp.type.value if comp.type else "computed"
        return "unknown"

    def scan(nodes, ctx, loops):
        for node in nodes:
            if node.kind == "if":
                for br in node.branches:
                    if br.test is not None:
                        try:
                            value(br.test, ctx)
                        except TypeError:
                            return br.test, loops
                        except Exception:  # noqa: BLE001 - not this test
                            pass
                    hit = scan(br.body, ctx, loops)
                    if hit:
                        return hit
            elif node.kind == "for" and node.target and node.iter:
                rows = ctx.get(node.iter)
                if isinstance(rows, list):
                    for i, row in enumerate(rows, start=1):
                        scoped = dict(ctx)
                        scoped[node.target] = row
                        scoped["loop"] = LoopInfo(i, len(rows))
                        hit = scan(
                            node.body, scoped, dict(loops, **{node.target: node.iter})
                        )
                        if hit:
                            return hit
        return None

    hit = scan(compiled.tree, context, {})
    if hit is None:
        return RenderError(
            "a condition in the template compares values of different types",
            hint="compare like with like (a date with a date, an amount with an "
            "amount in the same currency)",
            details={"error": "comparison of incompatible types"},
        )
    test, loops = hit
    typed = [f"{n} ({type_of(n, loops)})" for n in test.names]
    return RenderError(
        f"the condition `{test.src}` compares values that cannot be compared: "
        + " and ".join(typed),
        hint="compare like with like (a date with a date, an amount with an "
        "amount in the same currency); the template needs fixing",
        details={
            "condition": test.src,
            "fields": list(test.names),
            "types": {n: type_of(n, loops) for n in test.names},
        },
    )


def _refuse_if_incomplete(
    job: JobFile, compiled: CompiledTemplate, draft: bool
) -> list[Finding]:
    """Raise IncompleteError with every gap; else return the rule findings
    that do not block (warnings, acknowledged escalations)."""
    from coquill_engine.render.checks import completeness, evaluate_rules
    from coquill_engine.schema._base import to_jsonable

    gaps = completeness(job, compiled, draft=draft)
    rules = evaluate_rules(job, compiled)
    keep: list[Finding] = []
    for f in rules:
        if f.code == "RUL001" and f.severity is Severity.ERROR:
            gaps.append(Gap(f.subject or "", "rule", f.message))
        elif f.code == "RUL001":
            keep.append(f)
        # RUL002 is already an ``ack`` gap from completeness
    if gaps:
        names = ", ".join(g.field for g in gaps)
        raise IncompleteError(
            f"cannot render yet: {len(gaps)} gap(s): {names}",
            hint="answer, confirm or acknowledge each listed item, then finish again",
            details={
                "gaps": [to_jsonable(g) for g in gaps],
                "findings": [to_jsonable(f) for f in rules],
            },
        )
    return keep


def render_job(
    job: JobFile,
    compiled: CompiledTemplate,
    template: Path,
    job_dir: Path,
    *,
    draft: bool = False,
    pdf: bool = True,
    review_copy: bool = False,
    markdown: bool = False,
) -> RenderOutcome:
    """Raises IncompleteError (gaps), RenderError family, DependencyMissing.
    Does not mutate ``job``; the caller records outputs and events.
    ``markdown``: also write the Markdown rendition (``<stem>.md``), for a
    template that was handed over as text (DESIGN.md §27)."""
    from coquill_engine import util
    from coquill_engine.expr.environment import make_environment
    from coquill_engine.render.context import build_context
    from coquill_engine.word import adapter, review, structure, text
    from coquill_engine.word import scrub as word_scrub

    template = Path(template)
    job_dir = Path(job_dir)
    outcome = RenderOutcome()

    # 1-2. completeness and rules: refuse before anything is written
    outcome.findings.extend(_refuse_if_incomplete(job, compiled, draft))

    # 3. the one context
    mode = "draft" if draft else "final"
    context = build_context(job, compiled, mode=mode)
    if draft:
        from coquill_engine.render.context import resolve

        outcome.pending = sorted(resolve(job, compiled, mode=mode).pending)
    env = make_environment(purpose="render")

    stem = output_stem(job, compiled)
    if draft and not stem.endswith(DRAFT_SUFFIX):
        stem += DRAFT_SUFFIX
    is_draft = draft or stem.endswith(DRAFT_SUFFIX)
    names = {
        "docx": f"{stem}.docx",
        "txt": f"{stem}.txt",
        "md": f"{stem}.md",
        "review_docx": f"{stem}.review.docx",
    }

    job_dir.mkdir(parents=True, exist_ok=True)
    staging = job_dir / f".{stem}.partial"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    try:
        # 4. strict render; 5. scrub (+ OUT010)
        raw = staging / "render.partial.docx"
        _render(adapter, template, context, env, raw, compiled)
        _fix_zip_times(raw)
        final = staging / names["docx"]
        scrubbed = _scrubbed(word_scrub, raw, final, compiled)
        _refuse_leaks(scrubbed)
        outcome.findings.extend(scrubbed)
        raw.unlink()

        # 6. structural and output checks (ENG-17, ENG-4)
        checks = structure.check_output(
            final,
            expected_sections=structure.count_sections(template),
            literal_values=_literal_values(context),
        )
        failure = _check_failure(checks)
        if failure is not None:
            raise failure
        outcome.findings.extend(checks)

        # 7. text rendition
        (staging / names["txt"]).write_text(
            text.docx_to_text(final), encoding="utf-8", newline="\n"
        )

        if markdown:
            from coquill_engine.word import tomarkdown

            (staging / names["md"]).write_text(
                tomarkdown.docx_to_markdown(final), encoding="utf-8", newline="\n"
            )

        # 8. review copy: a separate render with marks, highlighted, scrubbed
        if review_copy:
            marked = build_context(job, compiled, mode=mode, mark=True)
            raw_r = staging / "review.partial.docx"
            _render(adapter, template, marked, env, raw_r, compiled)
            _fix_zip_times(raw_r)
            lit = staging / "review_hl.partial.docx"
            review.highlight_marked(raw_r, lit)
            raw_r.unlink()
            review_scrub = _scrubbed(
                word_scrub, lit, staging / names["review_docx"], compiled
            )
            _refuse_leaks(review_scrub)
            outcome.findings.extend(
                f for f in review_scrub if f not in outcome.findings
            )
            lit.unlink()

        # move into place
        at = util.utc_now_iso()
        order = ["docx", "txt"] + (["md"] if markdown else [])
        order += ["review_docx"] if review_copy else []
        for kind in order:
            os.replace(staging / names[kind], job_dir / names[kind])
        for kind in order:
            path = job_dir / names[kind]
            outcome.outputs.append(
                OutputRecord(
                    kind=kind,
                    path=names[kind],
                    sha256=_sha(path),
                    version=job.version,
                    draft=is_draft,
                    at=at,
                )
            )
    except CoquillError:
        raise
    except Exception as exc:  # noqa: BLE001 - never a traceback, never output
        raise RenderError(
            f"render failed: {type(exc).__name__}: {exc}",
            details={"error": f"{type(exc).__name__}: {exc}"},
        ) from None
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    # 9. PDF (soft, ENG-14)
    if pdf:
        from coquill_engine.word import pdf as word_pdf

        docx_path = job_dir / names["docx"]
        result = word_pdf.convert(docx_path, job_dir)
        if result.ok and result.path is not None and Path(result.path).is_file():
            outcome.outputs.append(
                OutputRecord(
                    kind="pdf",
                    path=Path(result.path).name,
                    sha256=_sha(Path(result.path)),
                    version=job.version,
                    draft=is_draft,
                    at=util.utc_now_iso(),
                )
            )
        else:
            outcome.handoffs.append(
                Handoff(
                    step="pdf",
                    reason=result.reason or "PDF conversion failed",
                    path=str(docx_path),
                )
            )
    return outcome
