"""Locate packs and choose the template file (ENG-9). Owner: WP-A2.

Stdlib only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.schema.lint import Finding

TEMPLATE_SUFFIXES = (".docx",)
LEGACY_TEMPLATE_SUFFIXES = (".md", ".markdown", ".html", ".htm")
REFUSED_SUFFIXES = (".doc", ".docm", ".dotx", ".dotm", ".rtf", ".odt")


@dataclass
class Pack:
    name: str  # folder name
    dir: Path
    template: Path
    overlay: Path | None  # coquill.yaml if present
    legacy_config: Path | None  # config.yaml if present
    writable: bool


def choose_template(pack_dir: Path) -> tuple[Path | None, list[Finding]]:
    """Exactly one ``*.docx`` in the pack root (not subfolders), ignoring names
    starting with ``~$`` or ``.``. Deterministic: never depends on listing
    order. Returns (path, findings); path is None when any finding is an error
    (PCK001/PCK002/PCK003/PCK006). ``Readme.md`` is not a template unless it is
    the only candidate *and* contains a ``{{`` tag (then PCK003)."""
    raise not_implemented("choose_template")


def load_pack(name_or_path: str, search_dirs: list[Path]) -> Pack:
    """Resolve a pack by folder name in ``search_dirs`` (in order: project
    ``templates/``, then bundled examples) or by path. Raises TemplateNotFound
    or PackLayoutError."""
    raise not_implemented("load_pack")


def list_packs(search_dirs: list[Path]) -> list[Path]:
    """Every folder that looks like a pack (holds a .docx or coquill.yaml)."""
    raise not_implemented("list_packs")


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
    ``status_warning`` (template changed since the job started)."""
    raise not_implemented("resolve_for_job")
