"""Run every lint stage over a pack. Owner: WP-B (overlay & lint).

Stdlib + vendored YAML/Jinja2 at call time; reaches Word only through
``template.compiler`` (which goes through the reader).

Who emits what: ``template.pack.choose_template`` gives PCK findings (the
runner calls it first, so a pack the compiler cannot open, such as v3's
HTML invoice, still gets a report); ``compile_pack(..., allow_errors=True)``
gives TPL, DOC, OVL and in-pack NAM findings; the runner adds only the
cross-library NAM002 pass in :func:`lint_library`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from coquill_engine.errors import NotFound, TemplateInvalid, TemplateNotFound
from coquill_engine.schema.common import Severity
from coquill_engine.schema.compiled import FieldSpec
from coquill_engine.schema.lint import Finding, LintReport

_SEVERITY_RANK = {
    Severity.ERROR: 0,
    Severity.ESCALATE: 1,
    Severity.WARNING: 2,
    Severity.NOTE: 3,
}


def lint_pack(pack_dir: Path, *, project_root: Path | None = None) -> LintReport:
    """All findings for one pack: PCK, TPL, DOC, OVL, NAM (DESIGN.md §6).

    Never raises for findings; raises only NotFound / DependencyMissing.
    Runs ``template.compiler.compile_pack(..., allow_errors=True)`` and returns
    its findings plus naming lint. Sorted by (severity, part, paragraph, code).
    """
    report, _ = _lint_one(Path(pack_dir), project_root=project_root)
    return report


def lint_library(templates_dir: Path) -> list[LintReport]:
    """``lint <dir> --all`` (AUT-12 library script): one report per pack folder.

    Every sorted subfolder not starting with ``.`` is a pack, including folders
    that hold no ``.docx`` (so v3's HTML pack is reported, not skipped). A
    folder holding only subfolders (``_examples/``) is a nested library.
    Each report also gets NAM002 for names that near-duplicate a name in
    another pack of the library (``data["library"] = True``, ``data["packs"]``).
    """
    templates_dir = Path(templates_dir)
    if not templates_dir.is_dir():
        raise NotFound(
            f"{templates_dir} is not a folder",
            hint="Give the templates folder, e.g. `lint templates --all`.",
        )
    results: list[tuple[LintReport, dict[str, FieldSpec]]] = []
    for pack_dir in _pack_dirs(templates_dir):
        results.append(_lint_one(pack_dir, project_root=None))
    owners: dict[str, list[str]] = {}
    for report, fields in results:
        for name in fields:
            owners.setdefault(name, []).append(report.pack)
    from coquill_engine.lint import naming

    for report, fields in results:
        if not fields:
            continue
        others = {n for n, packs in owners.items() if set(packs) - {report.pack}}
        library = others - set(fields)
        if not library:
            continue
        extra = []
        for f in naming.lint_names(fields, library_names=library):
            if f.code == "NAM002" and f.data.get("library"):
                f.data["packs"] = sorted(set(owners[f.data["b"]]) - {report.pack})
                extra.append(f)
        report.findings = _sorted(_dedupe(report.findings + extra))
    return [r for r, _ in results]


def _pack_dirs(root: Path) -> list[Path]:
    out: list[Path] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        entries = sorted(child.iterdir(), key=lambda p: p.name)
        has_files = any(e.is_file() and not e.name.startswith(".") for e in entries)
        has_dirs = any(e.is_dir() and not e.name.startswith(".") for e in entries)
        if not has_files and has_dirs:
            out.extend(_pack_dirs(child))
        else:
            out.append(child)
    return out


def _lint_one(
    pack_dir: Path, *, project_root: Path | None
) -> tuple[LintReport, dict[str, FieldSpec]]:
    if not pack_dir.is_dir():
        raise TemplateNotFound(
            f"no pack folder at {pack_dir}",
            hint="Give a pack folder name or path.",
        )
    from coquill_engine.template import pack as packmod

    template, findings = packmod.choose_template(pack_dir)
    findings = list(findings)
    overlay_path = pack_dir / "coquill.yaml"
    overlay_sha = _sha(overlay_path) if overlay_path.is_file() else None
    report = LintReport(
        pack=pack_dir.name, template_sha256=None, overlay_sha256=overlay_sha
    )
    fields: dict[str, FieldSpec] = {}
    if template is None or any(f.severity is Severity.ERROR for f in findings):
        # The compiler cannot run; still lint the overlay on its own.
        if overlay_path.is_file():
            from coquill_engine.template.overlay import load_overlay

            findings += load_overlay(overlay_path)[1]
        report.findings = _sorted(_dedupe(findings))
        return report, fields
    legacy = pack_dir / "config.yaml"
    pack = packmod.Pack(
        name=pack_dir.name,
        dir=pack_dir,
        template=template,
        overlay=overlay_path if overlay_path.is_file() else None,
        legacy_config=legacy if legacy.is_file() else None,
        writable=os.access(pack_dir, os.W_OK),
    )
    from coquill_engine.template import compiler

    try:
        compiled = compiler.compile_pack(pack, allow_errors=True)
    except TemplateInvalid as exc:
        # Fallback: compile_pack is specified not to raise with allow_errors.
        findings += [_as_finding(f) for f in (exc.details or {}).get("findings", [])]
        if not (exc.details or {}).get("findings"):
            raise
        report.template_sha256 = _sha(template)
    else:
        findings += list(compiled.findings)
        fields = compiled.fields
        report.template_sha256 = compiled.template.sha256
        report.overlay_sha256 = compiled.overlay.sha256 or overlay_sha
    report.findings = _sorted(_dedupe(findings))
    return report, fields


def _as_finding(f: Any) -> Finding:
    if isinstance(f, Finding):
        return f
    from coquill_engine.schema._base import from_jsonable

    return from_jsonable(Finding, f)


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _key(f: Finding) -> tuple:
    loc = f.location
    part = loc.part if loc else ""
    para = -1
    if loc is not None:
        para = loc.paragraph if loc.paragraph is not None else (loc.line or -1)
    return (_SEVERITY_RANK.get(f.severity, 9), part, para, f.code, f.subject or "")


def _sorted(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (_key(f), f.message))


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple] = set()
    out = []
    for f in findings:
        k = (f.code, f.message, f.subject, repr(f.location))
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out
