"""S5 enrich: compile + lint + the readable question table (decision 17). Owner: WP-J.

The model's overlay draft arrives as a YAML body; code validates it
(``template.overlay.parse_overlay``), compiles the tagged template with it,
and returns one row per question: label, help, type, default, rule.
Errors block S6.

As built (WP-J):

* The draft is written to ``overlay.draft.yaml`` exactly as it will be read
  (``yamlio.dump`` of the body), so every OVL finding's line is a line of
  that file. An empty body re-lints the existing draft (after S4 re-ran).
* The *working template* is ``build/template.scrubbed.docx``: the S4 output
  (``build/template.docx``, never modified) scrubbed with
  ``word.scrub.scrub`` (default list + ``plan.scrub`` + overlay
  ``scrub.remove``, minus overlay ``scrub.keep`` and the properties that hold
  a tag). DESIGN §12.7 scrubs "after the invariant check"; doing it here,
  not only at freeze, is what lets S5 compile and S6 render a template whose
  source held comments (the renderer and DOC003 refuse comments).
* Findings (overlay load + compile, every severity) are written to
  ``build/lint.json`` as a ``LintReport``. Any error marks S5 ``blocked``.
* Defaults are shown "proposed by Claude" until the author accepts them:
  the body may be ``{overlay: {...}, accept_defaults: [names], by: name}``
  (the bare overlay mapping is also accepted). Accepted names are kept in
  ``overlay.accepted.json``; freeze lists defaults still unaccepted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

DRAFT = "overlay.draft.yaml"
ACCEPTED = "overlay.accepted.json"
LINT = "build/lint.json"
TEMPLATE = "build/template.docx"
WORKING = "build/template.scrubbed.docx"
PLAN = "plan.json"

TABLE_HEAD = ["Field", "Label", "Question", "Help", "Type", "Default", "Rule"]


# --- shared helpers (S5, S6, S7) ----------------------------------------------


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_plan(ws):
    """``plan.json`` or None (an ``adopt`` workspace has no plan)."""
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import TagPlan

    path = ws.dir / PLAN
    if not path.is_file():
        return None
    return loads(TagPlan, path.read_text(encoding="utf-8"))


def load_draft(ws):
    """(Overlay, findings, sha256) of ``overlay.draft.yaml``."""
    from coquill_engine.errors import StateConflict
    from coquill_engine.template.overlay import parse_overlay

    path = ws.dir / DRAFT
    if not path.is_file():
        raise StateConflict(
            "no overlay draft yet",
            hint=f"send the overlay draft with `author enrich {ws.id}`",
        )
    text = path.read_bytes().decode("utf-8")
    overlay, findings = parse_overlay(text, file=DRAFT)
    return overlay, findings, sha256_file(path)


def tagged_template(ws) -> Path:
    from coquill_engine.errors import StateConflict

    path = ws.dir / TEMPLATE
    if not path.is_file():
        raise StateConflict(
            f"no tagged template ({TEMPLATE})",
            hint=f"run `author tag {ws.id}`",
        )
    return path


def compile_file(path: Path, overlay, *, pack: str, overlay_sha256: str | None):
    """Compile one template file with an overlay (no cache, no pack folder)."""
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.word import reader_for

    source = reader_for()(Path(path))
    return compile_source(
        source, overlay, pack_name=pack, overlay_sha256=overlay_sha256
    )


def scrub_lists(overlay, plan) -> tuple[list[str], list[str]]:
    keep = list(overlay.scrub.keep) if overlay is not None else []
    remove = list(overlay.scrub.remove) if overlay is not None else []
    if plan is not None:
        remove += [i for i in plan.scrub if i not in remove]
        for item, decision in sorted(plan.metadata_decisions.items()):
            if decision == "keep" and item not in keep:
                keep.append(item)
            elif decision == "remove" and item not in remove:
                remove.append(item)
    return keep, remove


def scrub_template(src: Path, out: Path, overlay, plan, *, pack: str):
    """Scrub ``src`` into ``out``; returns ``ScrubResult``. Properties that
    hold a tag are protected (read from a compile of ``src``)."""
    from coquill_engine.word import scrub as word_scrub

    pre = compile_file(src, overlay, pack=pack, overlay_sha256=None)
    keep, remove = scrub_lists(overlay, plan)
    out.parent.mkdir(parents=True, exist_ok=True)
    return word_scrub.scrub(
        src,
        out,
        keep=keep,
        remove=remove,
        tagged_properties=list(pre.tagged_properties),
    )


def working_compiled(ws, *, rescrub: bool = False):
    """(compiled, working template path, overlay, findings) for S6/S7, from the
    current draft. ``rescrub`` rebuilds the working template first."""
    overlay, load_findings, sha = load_draft(ws)
    working = ws.dir / WORKING
    if rescrub or not working.is_file():
        scrub_template(
            tagged_template(ws), working, overlay, load_plan(ws), pack=ws.record.pack
        )
    compiled = compile_file(working, overlay, pack=ws.record.pack, overlay_sha256=sha)
    findings = list(load_findings) + list(compiled.findings)
    compiled.findings = findings
    return compiled, working, overlay, findings


def accepted_defaults(ws) -> list[str]:
    path = ws.dir / ACCEPTED
    if not path.is_file():
        return []
    return list(json.loads(path.read_text(encoding="utf-8")).get("fields", []))


# --- S5 ---------------------------------------------------------------------------


def split_body(data: Any) -> tuple[Any, list[str], str | None]:
    """(overlay mapping or None, accept_defaults, by) from an enrich body."""
    from coquill_engine.errors import GrammarError

    if data is None:
        return None, [], None
    if not isinstance(data, dict):
        raise GrammarError("the enrich body must be the overlay mapping")
    if "overlay" in data:
        extra = set(data) - {"overlay", "accept_defaults", "by"}
        if extra:
            raise GrammarError(
                "unknown keys next to overlay: " + ", ".join(sorted(extra)),
                hint="use overlay:, accept_defaults: and by: only",
            )
        acc = data.get("accept_defaults") or []
        if isinstance(acc, str):
            acc = [acc]
        if not isinstance(acc, list) or not all(isinstance(a, str) for a in acc):
            raise GrammarError("accept_defaults must be a list of field names")
        return data.get("overlay"), list(acc), data.get("by")
    return data, [], None


def enrich(
    ws,
    overlay_yaml: str | None,
    *,
    now: str,
    accept_defaults: list[str] | None = None,
    by: str | None = None,
):
    """-> StageReport with ``table``. Writes the draft, the working template
    and ``build/lint.json``; marks S5 done, or blocked when any error."""
    from coquill_engine import util
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import StageReport
    from coquill_engine.schema.common import Severity
    from coquill_engine.schema.lint import LintReport

    wsmod.require_ready(ws.record, "S5")
    template = tagged_template(ws)
    files = []
    if overlay_yaml is not None:
        util.atomic_write(ws.dir / DRAFT, overlay_yaml.encode("utf-8"))
        files.append(DRAFT)
    if accept_defaults:
        prev = accepted_defaults(ws)
        merged = prev + [a for a in accept_defaults if a not in prev]
        util.atomic_write(
            ws.dir / ACCEPTED,
            json.dumps(
                {"by": by, "at": now, "fields": merged}, ensure_ascii=False, indent=1
            ).encode("utf-8"),
        )
        files.append(ACCEPTED)
    compiled, working, overlay, findings = working_compiled(ws, rescrub=True)
    files.append(WORKING)
    order = {Severity.ERROR: 0, Severity.ESCALATE: 1, Severity.WARNING: 2}
    findings.sort(key=lambda f: (order.get(f.severity, 3), f.code))
    report = LintReport(
        pack=ws.record.pack,
        template_sha256=compiled.template.sha256,
        overlay_sha256=compiled.overlay.sha256,
        findings=findings,
    )
    util.atomic_write(ws.dir / LINT, dumps(report).encode("utf-8"))
    files.append(LINT)
    errors = [f for f in findings if f.severity is Severity.ERROR]
    accepted = set(accepted_defaults(ws))
    table = question_table(compiled, accepted)
    summary = [
        f"{len(table) - 1} questions; {len(errors)} errors, "
        f"{sum(1 for f in findings if f.severity is Severity.WARNING)} warnings",
    ]
    for f in findings:
        if f.severity in (Severity.ERROR, Severity.WARNING) and len(summary) < 16:
            where = f.location.short() if f.location is not None else ""
            summary.append(f"{f.severity.value} {f.code} {where}: {f.message}".strip())
    proposed = [
        n
        for n, s in _all_specs(compiled)
        if s.default is not None and n not in accepted
    ]
    open_q = [f"default for {n} is proposed by Claude: accept it?" for n in proposed]
    inputs = sha256_file(template)[:32] + compiled.overlay.sha256[:32]
    if errors:
        wsmod.mark_stage(ws.record, "S5", "blocked", now=now)
        ws.record.stages["S5"].note = f"{len(errors)} lint errors"
        status = "blocked"
        summary.append("fix the errors in the overlay draft and send it again")
    else:
        wsmod.mark_stage(ws.record, "S5", "done", now=now, inputs_sha256=inputs)
        status = "done"
        summary.append(f"next: `author prove {ws.id}` with one answer set per source")
    return StageReport(
        stage="S5",
        status=status,
        summary=summary,
        table=table,
        open_questions=open_q[:10],
        files=files,
        severity=Severity.ERROR if errors else None,
    )


def _all_specs(compiled):
    for name in compiled.order or list(compiled.fields):
        spec = compiled.fields.get(name)
        if spec is None:
            continue
        yield name, spec
        for attr, ispec in spec.item_fields.items():
            yield f"{name}.{attr}", ispec


def _type_cell(spec) -> str:
    t = spec.type.value
    if spec.choices:
        t += ": " + ", ".join(
            c.key if c.label in (None, "", c.key) else f"{c.key} ({c.label})"
            for c in spec.choices
        )
    extra = [x for x in (spec.format, spec.currency) if x]
    if extra:
        t += " [" + ", ".join(extra) + "]"
    if not spec.required:
        t += ", optional"
    return t


def _default_cell(spec, accepted: bool) -> str:
    if spec.default is None:
        return ""
    from coquill_engine.job.apply import display_value

    if spec.default == "today":
        shown = "today"
    else:
        shown = display_value(spec, spec.default)
    return shown if accepted else f"{shown} (proposed by Claude)"


def _rules_for(compiled, name: str) -> str:
    out = []
    root = name.split(".", 1)[0]
    for r in compiled.rules:
        names = {n.split(".", 1)[0] for n in r.check.names} | set(r.fields)
        if root in names:
            out.append(f"{r.id} ({r.severity.value}): {r.message}")
    return "; ".join(out)


def question_table(compiled, accepted: set[str]) -> list[list[str]]:
    """Decision 17: one row per question: label, help, type, default, rule."""
    rows = [list(TABLE_HEAD)]
    for name, spec in _all_specs(compiled):
        rows.append(
            [
                name,
                spec.label,
                spec.ask,
                spec.help or "",
                _type_cell(spec),
                _default_cell(spec, name in accepted),
                _rules_for(compiled, name),
            ]
        )
    return rows
