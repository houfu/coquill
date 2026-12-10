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
import re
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


def verify_inputs(ws):
    """S5-S7 trust nothing on disk: ``plan.json`` must be the plan Gate 1
    wrote (package H's ``verify_plan``), and ``build/template.docx`` must be
    the file the S4 invariant check passed (``build/invariant.json``: result
    PASS, same template hash, same plan hash, same base). For an ``adopt``
    workspace (no plan, hand-tagged) the template must be the adopted source
    copy byte for byte. Raises ``InvariantFailed`` (exit 13) otherwise."""
    from coquill_engine.errors import InvariantFailed
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import InvariantReport

    template = tagged_template(ws)
    sha = sha256_file(template)

    def refuse(reason: str):
        return InvariantFailed(
            f"the tagged template cannot be trusted: {reason}",
            hint=f"run `author tag {ws.id}` (or `author verify`) again; never edit "
            "build/template.docx by hand",
            details={"template_sha256": sha, "reason": reason},
        )

    plan = load_plan(ws)
    if ws.record.entry == "S5" and plan is None:
        bases = [s for s in ws.record.sources if not s.refused]
        if not bases or bases[0].sha256 != sha:
            raise refuse("it is not the adopted template")
        return plan
    if plan is None:
        raise refuse("there is no plan.json")
    from coquill_engine.authoring.proposal import verify_plan

    verify_plan(ws)
    path = ws.dir / "build" / "invariant.json"
    if not path.is_file():
        raise refuse("no invariant check was recorded")
    report = loads(InvariantReport, path.read_text(encoding="utf-8"))
    from coquill_engine.authoring.invariant import plan_sha256

    if report.result != "PASS":
        raise refuse("the invariant check did not pass")
    if report.template_sha256 != sha:
        raise refuse("it changed after the invariant check passed")
    if report.plan_sha256 != plan_sha256(plan):
        raise refuse("the plan changed after the invariant check")
    base = ws.dir / "sources" / f"{plan.base_source_id}.docx"
    if not base.is_file() or sha256_file(base) != plan.base_sha256:
        raise refuse("the base source is not the one the plan was made from")
    if report.base_sha256 != plan.base_sha256:
        raise refuse("the invariant check was run on another base")
    return plan


def working_compiled(ws, *, rescrub: bool = True):
    """(compiled, working template path, overlay, findings) for S5-S7, from
    the current draft. The tagged template is verified first
    (:func:`verify_inputs`) and the working copy is always derived from it
    again, so it is never trusted from disk."""
    overlay, load_findings, sha = load_draft(ws)
    plan = verify_inputs(ws)
    working = ws.dir / WORKING
    scrub_template(tagged_template(ws), working, overlay, plan, pack=ws.record.pack)
    compiled = compile_file(working, overlay, pack=ws.record.pack, overlay_sha256=sha)
    findings = list(load_findings) + list(compiled.findings)
    compiled.findings = findings
    return compiled, working, overlay, findings


ORIGINS = ("author", "model_accepted")


def load_accepted(ws) -> dict:
    """``overlay.accepted.json``: ``defaults`` {name: default text accepted},
    ``wording`` {path: {text, origin}}, ``by``, ``at``."""
    path = ws.dir / ACCEPTED
    if not path.is_file():
        return {"defaults": {}, "wording": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("defaults", {})
    data.setdefault("wording", {})
    return data


def overlay_defaults(overlay) -> dict[str, str]:
    """Every default the overlay sets, by field name (``list.attr`` for an
    item field), as written."""
    out = {}
    for name, f in overlay.fields.items():
        if f.default is not None:
            out[name] = str(f.default)
        for attr, g in f.fields.items():
            if g.default is not None:
                out[f"{name}.{attr}"] = str(g.default)
    return out


_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")


_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def source_literals(ws) -> set[str]:
    """The base source's own words at each plan row: every literal, and the
    alternatives of a bracket (``[cheque/bank transfer]`` gives ``cheque``
    and ``bank transfer``)."""
    plan = load_plan(ws)
    out: set[str] = set()
    for e in plan.entries if plan is not None else []:
        lit = (e.literal or "").strip()
        out.add(lit)
        inner = lit[1 : lit.index("]")] if lit.startswith("[") and "]" in lit else lit
        out |= {a.strip() for a in inner.split("/") if a.strip()}
    return out


def printed_texts(overlay, literals: set[str] = frozenset()) -> dict[str, str]:
    """Overlay text that can print in the document, by path: the labels of
    a ``display: label`` choice; the keys of a choice that prints its key
    when a key is neither a plain identifier nor the source's own words
    (``literals``); literal text quoted in a ``format``; string literals in a
    computed value. Each is added wording (hard rule 1)."""
    out: dict[str, str] = {}

    def field(path: str, f) -> None:
        if f.display == "label":
            for key, c in f.choices.items():
                if c.label:
                    out[f"{path}.choices.{key}"] = c.label
        else:
            for key in f.choices:
                if not _IDENT.match(key) and key.strip() not in literals:
                    out[f"{path}.choices.{key}.key"] = key
        if f.format:
            lits = [a or b for a, b in _QUOTED.findall(f.format) if (a or b).strip()]
            if lits:
                out[f"{path}.format"] = f.format
        for attr, g in f.fields.items():
            field(f"{path}.fields.{attr}", g)

    for name, f in overlay.fields.items():
        field(f"fields.{name}", f)
    for name, c in overlay.computed.items():
        if any((a or b).strip() for a, b in _QUOTED.findall(c.expr)):
            out[f"computed.{name}"] = c.expr
    return out


def accepted_defaults(ws, overlay=None) -> list[str]:
    """Defaults the author accepted, as long as the default is unchanged."""
    acc = load_accepted(ws)["defaults"]
    if overlay is None:
        overlay = load_draft(ws)[0]
    current = overlay_defaults(overlay)
    return sorted(n for n, v in acc.items() if current.get(n) == v)


def unaccepted(ws, overlay) -> tuple[list[str], list[str]]:
    """(defaults still proposed by Claude, printing text without a recorded
    origin) for the current draft."""
    acc = load_accepted(ws)
    ok = set(accepted_defaults(ws, overlay))
    defaults = sorted(n for n in overlay_defaults(overlay) if n not in ok)
    wording = sorted(
        p
        for p, text in printed_texts(overlay, source_literals(ws)).items()
        if acc["wording"].get(p, {}).get("text") != text
        or acc["wording"].get(p, {}).get("origin") not in ORIGINS
    )
    return defaults, wording


# --- S5 ---------------------------------------------------------------------------


def split_body(data: Any) -> tuple[Any, list[str], str | None, dict[str, str]]:
    """(overlay mapping or None, accept_defaults, by, wording_origins) from an
    enrich body."""
    from coquill_engine.errors import GrammarError

    if data is None:
        return None, [], None, {}
    if not isinstance(data, dict):
        raise GrammarError("the enrich body must be the overlay mapping")
    if "overlay" in data:
        extra = set(data) - {"overlay", "accept_defaults", "by", "wording_origins"}
        if extra:
            raise GrammarError(
                "unknown keys next to overlay: " + ", ".join(sorted(extra)),
                hint="use overlay:, accept_defaults:, wording_origins: and by: only",
            )
        origins = data.get("wording_origins") or {}
        if not isinstance(origins, dict) or not all(
            isinstance(v, str) and v in ORIGINS for v in origins.values()
        ):
            raise GrammarError(
                "wording_origins maps a path to author or model_accepted",
                hint="e.g. fields.governing_law.choices.ny: author",
            )
        acc = data.get("accept_defaults") or []
        if isinstance(acc, str):
            acc = [acc]
        if not isinstance(acc, list) or not all(isinstance(a, str) for a in acc):
            raise GrammarError("accept_defaults must be a list of field names")
        return data.get("overlay"), list(acc), data.get("by"), dict(origins)
    return data, [], None, {}


def enrich(
    ws,
    overlay_yaml: str | None,
    *,
    now: str,
    accept_defaults: list[str] | None = None,
    by: str | None = None,
    wording_origins: dict[str, str] | None = None,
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
    verify_inputs(ws)
    files = []
    if overlay_yaml is not None:
        util.atomic_write(ws.dir / DRAFT, overlay_yaml.encode("utf-8"))
        files.append(DRAFT)
    if accept_defaults or wording_origins:
        from coquill_engine.errors import GrammarError

        draft = load_draft(ws)[0]
        acc = load_accepted(ws)
        defaults = overlay_defaults(draft)
        texts = printed_texts(draft, source_literals(ws))
        bad = [a for a in accept_defaults or [] if a not in defaults]
        bad += [p for p in wording_origins or {} if p not in texts]
        if bad:
            raise GrammarError(
                "nothing in the draft to accept at: " + ", ".join(bad),
                hint="accept_defaults names fields with a default; "
                "wording_origins names printing text (see the open questions)",
            )
        for name in accept_defaults or []:
            acc["defaults"][name] = defaults[name]
        for path, origin in (wording_origins or {}).items():
            acc["wording"][path] = {"text": texts[path], "origin": origin}
        acc["by"], acc["at"] = by, now
        util.atomic_write(
            ws.dir / ACCEPTED,
            json.dumps(acc, ensure_ascii=False, indent=1, sort_keys=True).encode(
                "utf-8"
            ),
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
    _d, wording = unaccepted(ws, overlay)
    texts = printed_texts(overlay, source_literals(ws))
    open_q += [
        f"{p} prints in the document: {texts[p]!r}; who wrote it (author or "
        "model_accepted)?"
        for p in wording
    ]
    inputs = sha256_file(template)[:32] + compiled.overlay.sha256[:32]
    if wording:
        summary.append(
            "printing text without a recorded origin: "
            + ", ".join(wording)
            + " (send wording_origins: author or model_accepted)"
        )
    if errors or wording:
        wsmod.mark_stage(ws.record, "S5", "blocked", now=now)
        ws.record.stages["S5"].note = (
            f"{len(errors)} lint errors, {len(wording)} printing texts without origin"
        )
        status = "blocked"
        summary.append("fix the overlay draft and send it again")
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
        severity=Severity.ERROR if errors or wording else None,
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
