"""Locate packs and choose the template file (ENG-9). Owner: WP-A2.

Stdlib only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from coquill_engine.errors import PackLayoutError, TemplateNotFound
from coquill_engine.schema.common import SourceLocation, Story
from coquill_engine.schema.lint import Finding

TEMPLATE_SUFFIXES = (".docx",)
LEGACY_TEMPLATE_SUFFIXES = (".md", ".markdown", ".html", ".htm")
REFUSED_SUFFIXES = (".doc", ".docm", ".dotx", ".dotm", ".rtf", ".odt")

_LEGACY_FORMAT = {
    ".md": "Markdown",
    ".markdown": "Markdown",
    ".html": "HTML",
    ".htm": "HTML",
}
_REFUSED_FORMAT = {
    ".doc": "a Word 97-2003 document (.doc)",
    ".docm": "a macro-enabled document (.docm)",
    ".dotx": "a Word template (.dotx)",
    ".dotm": "a macro-enabled template (.dotm)",
    ".rtf": "Rich Text Format (.rtf)",
    ".odt": "an OpenDocument text file (.odt)",
}


@dataclass
class Pack:
    name: str  # folder name
    dir: Path
    template: Path
    overlay: Path | None  # coquill.yaml if present
    legacy_config: Path | None  # config.yaml if present
    writable: bool


def _root_files(pack_dir: Path) -> list[Path]:
    try:
        entries = sorted(pack_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    return [p for p in entries if p.is_file() and not p.name.startswith(("~$", "."))]


def _has_tag(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "{{" in text or "{%" in text


def _loc(pack_dir: Path, name: str | None = None) -> SourceLocation:
    return SourceLocation(part=name or pack_dir.name, story=Story.OTHER)


def choose_template(pack_dir: Path) -> tuple[Path | None, list[Finding]]:
    """Exactly one ``*.docx`` in the pack root (not subfolders), ignoring names
    starting with ``~$`` or ``.``. Deterministic: never depends on listing
    order. Returns (path, findings); path is None when any finding is an error
    (PCK001/PCK002/PCK003/PCK006). ``Readme.md`` is not a template unless it is
    the only candidate *and* contains a ``{{`` tag (then PCK003)."""
    from coquill_engine.lint.registry import make

    pack_dir = Path(pack_dir)
    pack = pack_dir.name
    files = _root_files(pack_dir)
    by_suffix: dict[str, list[Path]] = {}
    for f in files:
        by_suffix.setdefault(f.suffix.lower(), []).append(f)
    findings: list[Finding] = []

    names = {f.name for f in files}
    if "config.yaml" in names and "coquill.yaml" not in names:
        findings.append(
            make("PCK004", location=_loc(pack_dir), subject=pack, pack=pack)
        )
    if "manifest.yaml" in names:
        findings.append(
            make("PCK005", location=_loc(pack_dir, "manifest.yaml"), subject=pack)
        )

    docx = [f for s in TEMPLATE_SUFFIXES for f in by_suffix.get(s, [])]
    docx.sort(key=lambda p: p.name)
    if len(docx) == 1:
        return docx[0], findings
    if len(docx) > 1:
        listed = ", ".join(p.name for p in docx)
        findings.append(
            make(
                "PCK002",
                location=_loc(pack_dir),
                subject=pack,
                pack=pack,
                count=len(docx),
                files=listed,
            )
        )
        return None, findings

    refused = sorted(
        (f for s in REFUSED_SUFFIXES for f in by_suffix.get(s, [])),
        key=lambda p: p.name,
    )
    if refused:
        for f in refused:
            findings.append(
                make(
                    "PCK006",
                    location=_loc(pack_dir, f.name),
                    subject=f.name,
                    file=f.name,
                    format=_REFUSED_FORMAT[f.suffix.lower()],
                )
            )
        return None, findings

    legacy = sorted(
        (
            f
            for s in LEGACY_TEMPLATE_SUFFIXES
            for f in by_suffix.get(s, [])
            if _has_tag(f)
        ),
        key=lambda p: p.name,
    )
    if legacy:
        for f in legacy:
            findings.append(
                make(
                    "PCK003",
                    location=_loc(pack_dir, f.name),
                    subject=f.name,
                    file=f.name,
                    format=_LEGACY_FORMAT[f.suffix.lower()],
                )
            )
        return None, findings

    findings.append(make("PCK001", location=_loc(pack_dir), subject=pack, pack=pack))
    return None, findings


def _make_pack(pack_dir: Path, template: Path) -> Pack:
    overlay = pack_dir / "coquill.yaml"
    legacy = pack_dir / "config.yaml"
    return Pack(
        name=pack_dir.name,
        dir=pack_dir,
        template=template,
        overlay=overlay if overlay.is_file() else None,
        legacy_config=legacy if legacy.is_file() else None,
        writable=os.access(pack_dir, os.W_OK),
    )


def _pack_from_dir(pack_dir: Path) -> Pack:
    template, findings = choose_template(pack_dir)
    if template is None:
        errors = [f for f in findings if f.severity.value == "error"]
        raise PackLayoutError(
            "; ".join(f.message for f in errors),
            hint=errors[0].fix if errors else None,
            details={"findings": errors, "pack": pack_dir.name},
        )
    return _make_pack(pack_dir, template)


def _looks_like_path(name_or_path: str) -> bool:
    return (
        "/" in name_or_path
        or "\\" in name_or_path
        or name_or_path.startswith(".")
        or Path(name_or_path).is_absolute()
    )


def load_pack(name_or_path: str, search_dirs: list[Path]) -> Pack:
    """Resolve a pack by folder name in ``search_dirs`` (in order: project
    ``templates/``, then bundled examples) or by path. Raises TemplateNotFound
    or PackLayoutError."""
    if _looks_like_path(name_or_path):
        p = Path(name_or_path).expanduser()
        if p.is_file() and p.suffix.lower() in TEMPLATE_SUFFIXES:
            return _make_pack(p.parent, p)
        if p.is_dir():
            return _pack_from_dir(p)
        raise TemplateNotFound(
            f"No template pack at {name_or_path}",
            details={"name": name_or_path},
        )
    for d in search_dirs:
        cand = Path(d) / name_or_path
        if cand.is_dir():
            return _pack_from_dir(cand)
    known = sorted({p.name for p in list_packs(search_dirs)})
    raise TemplateNotFound(
        f"No template pack named {name_or_path}",
        details={"name": name_or_path, "suggestions": known},
    )


def list_packs(search_dirs: list[Path]) -> list[Path]:
    """Every folder that looks like a pack (holds a .docx or coquill.yaml)."""
    out: list[Path] = []
    for d in search_dirs:
        try:
            children = sorted(Path(d).iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if not child.is_dir() or child.name.startswith("."):
                continue
            files = _root_files(child)
            if any(
                f.suffix.lower() in TEMPLATE_SUFFIXES or f.name == "coquill.yaml"
                for f in files
            ):
                out.append(child)
    return out


def _sha(path: Path) -> str | None:
    from coquill_engine import util

    try:
        return util.sha256_file(path)
    except OSError:
        return None


def resolve_for_job(
    pack_dir: str,
    pack_name: str,
    template_sha256: str,
    search_dirs: list[Path],
    *,
    override: Path | None = None,
) -> Pack:
    """Pack resolution for job commands (DESIGN.md §9.9): ``override``
    (``resume --template``) if given; else ``pack_dir`` when its template's
    sha256 equals ``template_sha256``; else the pack named ``pack_name`` in
    ``search_dirs``; else TemplateNotFound naming the expected hash. A pack
    found by name whose hash differs is used with OVL005-style warning
    ``status_warning`` (template changed since the job started).

    The caller detects that case by comparing ``util.sha256_file(pack.template)``
    with the job's hash; this function only resolves."""
    if override is not None:
        override = Path(override)
        if override.is_file():
            return _make_pack(override.parent, override)
        return _pack_from_dir(override)
    if pack_dir:
        d = Path(pack_dir)
        if d.is_dir():
            template, _ = choose_template(d)
            if template is not None and _sha(template) == template_sha256:
                return _make_pack(d, template)
    for d in search_dirs:
        cand = Path(d) / pack_name
        if cand.is_dir():
            template, _ = choose_template(cand)
            if template is not None:
                return _make_pack(cand, template)
    raise TemplateNotFound(
        f"The template for this job ({pack_name}, sha256 {template_sha256[:12]}…) was not found",
        hint="Attach the template with `resume <job file> --template <path>`.",
        details={"pack": pack_name, "template_sha256": template_sha256},
    )
