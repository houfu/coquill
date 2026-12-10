"""Templates the user hands over as a file (GEN-14; DESIGN.md §27). Stdlib only.

``start``, ``fill`` and ``batch`` resolve their template through
:func:`resolve_template`. A pack name, a pack folder and a file inside a pack
(a folder with ``coquill.yaml``, or a folder directly under ``templates/``)
resolve as before (``template.pack.load_pack``). Any other file is *taken
in*: a ``.docx`` is copied, a ``.md``/``.markdown``/``.txt`` is converted to
Word (``word.fromtext``), into a private pack of its own::

    <root>/.coquill/packs/<first 12 hex of the source sha256>/<name>/
        <name>.docx
        origin.json

So the user's file is never written beside (no cache, no overlay in an
upload folder), two files in one folder never make an ambiguous pack, and
the same file taken in twice is the same pack. A taken-in pack has no
overlay: it is ``draft`` and every start warns (PCK007), as for any template
nobody approved. ``origin.json`` says where the pack came from; the renderer
reads it to add a Markdown rendition for a pack that began as text.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from coquill_engine.errors import PackLayoutError, TemplateNotFound
from coquill_engine.paths import ProjectPaths
from coquill_engine.template.pack import (
    REFUSED_SUFFIXES,
    TEMPLATE_SUFFIXES,
    Pack,
    _looks_like_path,
    _make_pack,
    load_pack,
)

TEXT_SUFFIXES = (".md", ".markdown", ".txt")
TAKEN_SUFFIXES = TEMPLATE_SUFFIXES + TEXT_SUFFIXES
ORIGIN_FILE = "origin.json"
ORIGIN_SCHEMA = "coquill.origin/1"
PACKS_DIR = "packs"  # <root>/.coquill/packs
MAX_TEXT_BYTES = 2_000_000


def packs_root(paths: ProjectPaths) -> Path:
    return paths.state / PACKS_DIR


def safe_name(stem: str) -> str:
    """A folder and file name for a taken-in pack, from the source's stem."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-")
    return name or "template"


def handed_file(arg: str, paths: ProjectPaths) -> Path | None:
    """The file ``arg`` names, or None when it names no file: a path to a
    file, or a bare file name found in the working folder or the project
    root (``client_form.docx`` is what a user says, not ``./client_form.docx``)."""
    if not arg:
        return None
    if _looks_like_path(arg):
        p = Path(arg).expanduser()
        return p.resolve() if p.is_file() else None
    if Path(arg).suffix.lower() not in TAKEN_SUFFIXES + REFUSED_SUFFIXES:
        return None
    for base in (Path.cwd(), paths.root):
        p = base / arg
        if p.is_file():
            return p.resolve()
    return None


def in_pack(path: Path, paths: ProjectPaths) -> bool:
    """``path`` (a ``.docx``) is the template of a pack folder: the folder has
    an overlay, or sits directly under a templates folder."""
    folder = path.parent
    if (folder / "coquill.yaml").is_file():
        return True
    try:
        search = {Path(d).resolve() for d in paths.template_search}
    except OSError:
        search = set()
    return folder.parent.resolve() in search


def read_text_file(path: Path) -> str:
    """The text of a handed-over text file: UTF-8 (a BOM is dropped)."""
    from coquill_engine.errors import InputRefused

    raw = path.read_bytes()
    if len(raw) > MAX_TEXT_BYTES:
        raise InputRefused(
            f"{path.name} is {len(raw)} bytes; a text template is at most "
            f"{MAX_TEXT_BYTES}",
            hint="give the template as a Word document instead",
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputRefused(
            f"{path.name} is not UTF-8 text (byte {exc.start})",
            hint="save the file as UTF-8, or give a Word document",
        ) from exc


def write_origin(pack_dir: Path, data: dict[str, Any]) -> None:
    from coquill_engine import util

    body = dict(data)
    body["schema"] = ORIGIN_SCHEMA
    util.atomic_write(
        pack_dir / ORIGIN_FILE,
        (json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
            "utf-8"
        ),
    )


def origin(pack_dir: Path | str | None) -> dict[str, Any] | None:
    """``origin.json`` of a taken-in or adapted pack, or None for any other
    pack (and for a file that does not parse: it is never trusted blindly)."""
    if not pack_dir:
        return None
    path = Path(pack_dir) / ORIGIN_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != ORIGIN_SCHEMA:
        return None
    return data


def source_format(path: Path) -> str:
    """``word`` | ``markdown`` | ``text`` for a file :func:`take_in` accepts."""
    suffix = path.suffix.lower()
    if suffix in TEMPLATE_SUFFIXES:
        return "word"
    return "text" if suffix == ".txt" else "markdown"


def refuse_unreadable(path: Path) -> None:
    """Raise for a file that is neither Word nor text: PCK006 for the Word
    formats v4 does not read, a plain not-found otherwise."""
    suffix = path.suffix.lower()
    if suffix in TAKEN_SUFFIXES:
        return
    if suffix in REFUSED_SUFFIXES:
        from coquill_engine.lint.registry import make
        from coquill_engine.template.pack import _REFUSED_FORMAT

        finding = make(
            "PCK006",
            subject=path.name,
            file=path.name,
            format=_REFUSED_FORMAT[suffix],
        )
        raise PackLayoutError(
            finding.message,
            hint=finding.fix,
            details={"findings": [finding], "pack": path.name},
        )
    raise TemplateNotFound(
        f"{path.name} is not a template CoQuill can read",
        hint="give a Word document (.docx), or the template as text " "(.md or .txt)",
        details={"name": path.name},
    )


def docx_for(path: Path, out: Path) -> None:
    """Write the Word form of ``path`` to ``out``: a copy of a ``.docx``, the
    conversion of a text file."""
    from coquill_engine import util

    if source_format(path) == "word":
        util.atomic_write(out, path.read_bytes())
        return
    from coquill_engine.word import fromtext

    util.atomic_write(out, fromtext.docx_bytes(read_text_file(path)))


def take_in(path: Path, paths: ProjectPaths) -> Pack:
    """The private pack for the handed-over file ``path`` (made on first use).

    Raises PackLayoutError (a Word format v4 does not read), TemplateNotFound
    (any other kind of file) or InputRefused (text that is not UTF-8)."""
    from coquill_engine import util

    path = Path(path)
    refuse_unreadable(path)
    sha = util.sha256_file(path)
    name = safe_name(path.stem)
    pack_dir = packs_root(paths) / sha[:12] / name
    template = pack_dir / f"{name}.docx"
    known = origin(pack_dir)
    if not (template.is_file() and known and known.get("source_sha256") == sha):
        pack_dir.mkdir(parents=True, exist_ok=True)
        docx_for(path, template)
        write_origin(
            pack_dir,
            {
                "kind": "template",
                "format": source_format(path),
                "source_name": path.name,
                "source_sha256": sha,
            },
        )
    return _make_pack(pack_dir, template)


def resolve_template(arg: str, paths: ProjectPaths) -> Pack:
    """The pack for a ``start``/``fill``/``batch`` template argument: a pack
    name, a pack folder, a file inside a pack, or a file to take in."""
    path = handed_file(arg, paths)
    if path is None:
        try:
            return load_pack(arg, list(paths.template_search))
        except TemplateNotFound:
            if Path(arg).suffix.lower() not in TAKEN_SUFFIXES + REFUSED_SUFFIXES:
                raise
        raise TemplateNotFound(
            f"No file at {arg}",
            hint="check the path; a template is a pack name, a pack folder, "
            "or a .docx, .md or .txt file",
            details={"name": arg},
        )
    if path.suffix.lower() in TEMPLATE_SUFFIXES and in_pack(path, paths):
        return _make_pack(path.parent, path)
    return take_in(path, paths)


def require_fields(pack: Pack, compiled: Any) -> None:
    """Refuse a taken-in file that has nothing to fill in: it is a document,
    not a template, and ``adapt`` is the way to draft from it."""
    data = origin(pack.dir)
    if data is None or data.get("kind") != "template" or compiled.fields:
        return
    source = data.get("source_name") or pack.template.name
    raise PackLayoutError(
        f"{source} has no {{{{ }}}} tags, so there is nothing to fill in",
        hint=f"to draft from it as an earlier document, run `adapt` on {source}",
        details={"pack": pack.name},
    )


def loose_files(paths: ProjectPaths, *, limit: int = 5) -> list[tuple[str, str]]:
    """Files in the project root that ``find`` offers beside the packs:
    ``(name, kind)`` with kind ``template`` (it holds tags) or ``document``
    (a Word file without tags). A text file is listed only when it holds
    tags, since a project root is full of text that is no template."""
    import zipfile

    out: list[tuple[str, str]] = []
    try:
        names = sorted(os.listdir(paths.root))
    except OSError:
        return out
    for name in names:
        if name.startswith(("~$", ".")):
            continue
        path = paths.root / name
        suffix = path.suffix.lower()
        if suffix not in TAKEN_SUFFIXES or not path.is_file():
            continue
        try:
            if suffix in TEMPLATE_SUFFIXES:
                with zipfile.ZipFile(path) as z:
                    xml = z.read("word/document.xml").decode("utf-8", "replace")
                tagged = "{{" in xml or "{%" in xml
            else:
                if path.stat().st_size > MAX_TEXT_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                tagged = "{{" in text or "{%" in text
                if not tagged:
                    continue
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
        out.append((name, "template" if tagged else "document"))
        if len(out) >= limit:
            break
    return out
