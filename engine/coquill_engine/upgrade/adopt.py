"""``adopt``: an existing hand-tagged template enters authoring at S5 (AUT-2).
Owner: WP-K.

Takes the intake provenance body for its one source (the template), so
freeze's AUT-16 check can pass. Lints the pack (errors block), creates ``author/<pack>`` with the template as
base and the S4 output (no tag plan: the invariant check is not applicable
and is recorded as such), drafts an overlay skeleton from the compiled
fields, proposes ``review: required`` when meta.category is legal or the
template looks legal (party/governing-law/execution vocabulary).

As built:

* S0 is the real intake (``authoring.intake.intake``): the template is copied
  to ``sources/src1.docx``, hashed, censused, and its provenance and reuse
  confirmation recorded exactly as ``author intake`` would. A census refusal
  blocks adoption the same way (exit 9).
* S1-S4 are marked done with a note saying why each is not applicable; S4's
  note records "invariant check: not applicable (hand-tagged)". The template
  is copied to ``build/template.docx`` (the S4 output S5 compiles).
* ``overlay.draft.yaml``: the pack's own ``coquill.yaml`` when it has one
  (provenance and review added if missing), else a skeleton with one entry per
  compiled field (label, ask, and type when not text), ``meta`` (display
  name, category, provenance from the body) and ``review: required`` when
  the template reads as a legal document. The model edits it and sends it to
  ``author enrich``.
* A pack v4 cannot read (v3 Markdown/HTML: PCK003, a .doc, two .docx) is
  refused with the PCK finding's message, before any workspace exists.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

#: Words that make a document read as a legal agreement (3+ distinct hits).
_LEGAL_WORDS = (
    r"\bagreement\b",
    r"\bparty\b|\bparties\b",
    r"\bgoverning law\b|\bgoverned by\b",
    r"\bhereby\b|\bhereto\b|\bhereunder\b",
    r"\bin witness whereof\b|\bexecuted\b|\bsignatory\b",
    r"\bconfidential",
    r"\bindemnif",
    r"\bjurisdiction\b|\bcourts?\b",
    r"\bterminat",
)


def looks_legal(text: str, category: str | None = None) -> bool:
    if category and category.strip().lower() == "legal":
        return True
    low = text.lower()
    return sum(1 for w in _LEGAL_WORDS if re.search(w, low)) >= 3


def _template_text(template: Path) -> str:
    from coquill_engine.word.text import docx_to_text

    try:
        return docx_to_text(template)
    except Exception:  # noqa: BLE001 - a heuristic only
        return ""


def _pretty(pack: str) -> str:
    words = re.split(r"[_\-\s]+", pack)
    return " ".join(w if w.isupper() else w.capitalize() for w in words if w)


def _skeleton(
    pack: str,
    compiled,
    *,
    legal: bool,
    provenance: dict | None,
) -> dict:
    meta: dict = {"display_name": _pretty(pack)}
    meta["category"] = "legal" if legal else "general"
    if provenance:
        meta["provenance"] = provenance
    out: dict = {"coquill": "3", "meta": meta}
    if legal:
        out["review"] = "required"
    fields: dict = {}
    for name, spec in compiled.fields.items():
        f: dict = {"label": spec.label, "ask": spec.ask}
        if spec.type.value != "text":
            f["type"] = spec.type.value
        if spec.item_fields:
            f["fields"] = {}
            for sub, s in spec.item_fields.items():
                g: dict = {"label": s.label, "ask": s.ask}
                if s.type.value != "text":
                    g["type"] = s.type.value
                f["fields"][sub] = g
        fields[name] = f
    if fields:
        out["fields"] = fields
    return out


def _pack_provenance(record) -> dict | None:
    src = next((s for s in record.sources if s.role == "base"), None)
    if src is None or not src.origin:
        return None
    p: dict = {"source": src.origin, "share_scope": src.share_scope}
    if src.licence:
        p["licence"] = src.licence
    if src.attribution:
        p["attribution"] = src.attribution
    return p


def _draft_fields(text: str) -> dict:
    from coquill_engine import yamlio

    try:
        data = yamlio.load(text) or {}
    except Exception:  # noqa: BLE001 - our own draft; a heuristic only
        return {}
    fields = data.get("fields") if isinstance(data, dict) else None
    return fields if isinstance(fields, dict) else {}


def precheck(paths, pack_dir: Path):
    """Layout (PCK) and lint checks, before any workspace file is written.
    -> (template path, LintReport). Raises PackLayoutError, LintErrors."""
    from coquill_engine.errors import LintErrors, PackLayoutError, TemplateNotFound
    from coquill_engine.lint.runner import lint_pack
    from coquill_engine.schema.common import Severity
    from coquill_engine.template.pack import choose_template

    pack_dir = Path(pack_dir)
    if not pack_dir.is_dir():
        raise TemplateNotFound(f"no pack folder at {pack_dir}")
    template, pck = choose_template(pack_dir)
    if template is None:
        errors = [f for f in pck if f.severity is Severity.ERROR]
        raise PackLayoutError(
            "; ".join(f.message for f in errors) or "no template in the pack",
            hint=errors[0].fix if errors else None,
            details={"pack": pack_dir.name, "codes": [f.code for f in errors]},
        )
    report = lint_pack(pack_dir, project_root=getattr(paths, "root", None))
    errors = [f for f in report.findings if f.severity is Severity.ERROR]
    if errors:
        raise LintErrors(
            f"{pack_dir.name} has {len(errors)} lint error(s); fix them before "
            "adopting: " + "; ".join(f"{f.code} {f.message}" for f in errors[:5]),
            hint=f"run `lint {pack_dir.name}` for the located list",
            details={"findings": errors},
        )

    return template, report


def adopt(paths, pack_dir: Path, *, provenance: dict, now: str, ws=None, checked=None):
    """-> schema.authoring.StageReport.

    ``ws``: a locked new workspace handle (the command makes it with
    ``workspace.create(entry="S5")`` + ``lock_new``); when None one is made
    and saved here."""
    from coquill_engine import util, yamlio
    from coquill_engine.authoring import intake as intake_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.schema.authoring import StageReport
    from coquill_engine.schema.common import Severity
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.template.overlay import parse_overlay
    from coquill_engine.word import reader_for

    pack_dir = Path(pack_dir)
    template, report = checked or precheck(paths, pack_dir)

    own = ws is None
    if own:
        ws = wsmod.create(paths, pack_dir.name, entry="S5", now=now)
        cm = wsmod.lock_new(ws, command="adopt")
        cm.__enter__()
    try:
        record = ws.record
        # S0: the real intake, the template as the one (base) source.
        s0 = intake_mod.intake(
            ws, [template], base=str(template), provenance=provenance or {}, now=now
        )
        if s0.status == "blocked":
            if own:
                wsmod.save(paths, ws)
            return s0
        why = {
            "S1": "not applicable (adopted: the template is already tagged)",
            "S2": "not applicable (adopted: no proposal; the tags are the author's)",
            "S3": "not applicable (adopted: Gate 1 was the original author's)",
            "S4": "invariant check: not applicable (hand-tagged)",
        }
        build = ws.dir / "build"
        build.mkdir(parents=True, exist_ok=True)
        built = build / "template.docx"
        shutil.copyfile(template, built)
        sha = util.sha256_file(built)
        for stage, note in why.items():
            wsmod.mark_stage(record, stage, "done", now=now, inputs_sha256=sha)
            record.stages[stage].note = note

        # Overlay draft for S5.
        compiled = compile_source(
            reader_for()(built), None, pack_name=pack_dir.name, overlay_sha256=None
        )
        own_overlay = pack_dir / "coquill.yaml"
        category = None
        text_files = []
        prov = _pack_provenance(record)
        if own_overlay.is_file():
            draft_text = own_overlay.read_text(encoding="utf-8")
            data = yamlio.load(draft_text) or {}
            meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
            category = meta.get("category") if isinstance(meta, dict) else None
            legal = looks_legal(_template_text(template), category)
            changed = False
            if prov and not meta.get("provenance"):
                meta["provenance"] = prov
                changed = True
            if legal and data.get("review") != "required":
                data["review"] = "required"
                changed = True
            if changed:
                data["meta"] = meta
                draft_text = (
                    "# From the pack's coquill.yaml; adopt added provenance and/or "
                    "review: required.\n" + yamlio.dump(data)
                )
            source_note = "the pack's own coquill.yaml"
        else:
            legal = looks_legal(_template_text(template), None)
            draft_text = (
                "# Overlay skeleton drafted by `adopt` from the template's fields.\n"
                "# Edit the wording, then send it to `author enrich`.\n"
                + yamlio.dump(
                    _skeleton(pack_dir.name, compiled, legal=legal, provenance=prov)
                )
            )
            source_note = "a skeleton from the compiled fields"
        _, ofind = parse_overlay(draft_text, file="overlay.draft.yaml")
        draft = ws.dir / "overlay.draft.yaml"
        util.atomic_write(draft, draft_text.encode("utf-8"))
        text_files.append("overlay.draft.yaml")

        table = [["field", "type", "label", "ask"]]
        for name, spec in compiled.fields.items():
            table.append([name, spec.type.value, spec.label, spec.ask])
        warnings = [f for f in report.findings if f.severity is not Severity.NOTE]
        summary = [
            f"adopted {template.name} into {ws.id} at S5 (S1-S4 not applicable; "
            "invariant check: not applicable, hand-tagged)",
            f"lint: {len(report.findings)} findings, 0 errors, "
            f"{len(warnings)} warnings",
            f"overlay draft: {source_note}"
            + (
                "; review: required proposed (the template reads as a legal "
                "document)"
                if legal
                else ""
            ),
            f"next: `author enrich {ws.id} --in <overlay draft>` "
            "(start from overlay.draft.yaml)",
        ]
        oq = list(s0.open_questions)
        defaults = sorted(
            n
            for n, spec in _draft_fields(draft_text).items()
            if isinstance(spec, dict) and spec.get("default") not in (None, "")
        )
        if defaults:
            oq.append(
                "defaults in the draft that the author must accept at `author "
                "enrich` (accept_defaults) before freeze: " + ", ".join(defaults)
            )
        if not own_overlay.is_file() and (pack_dir / "config.yaml").is_file():
            oq.append(
                f"{pack_dir.name} has a v2/v3 config.yaml but no coquill.yaml: its "
                "wording is not in this draft. Run `migrate "
                f"{pack_dir.name} --write` and adopt again, or copy the wording "
                "into the draft by hand."
            )
        for f in ofind:
            if f.severity is Severity.ERROR:  # pragma: no cover - our own draft
                oq.append(f"overlay draft: {f.code} {f.message}")
        if own:
            wsmod.save(paths, ws)
        return StageReport(
            stage="S5",
            status="ready",
            summary=summary,
            table=table,
            open_questions=oq,
            files=["workspace.json", "census.json", "sources/src1.docx"]
            + ["build/template.docx"]
            + text_files,
        )
    finally:
        if own:
            cm.__exit__(None, None, None)
