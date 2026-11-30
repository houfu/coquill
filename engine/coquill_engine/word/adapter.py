"""THE adapter to docxtpl and python-docx (ENG-20). Owner: WP-C1.

This module names exactly what the engine relies on from the rendering
library. It is the only module that imports ``docxtpl`` or ``docx``, and it
does so inside functions. The probe corpus runs against it as a conformance
suite (tests/unit/word/test_conformance.py).

What we rely on from docxtpl (and nothing else):
  1. ``DocxTemplate.patch_xml(xml)`` -- the pre-processing: joins tags split
     across runs, straightens curly quotes in tags, ``{%p/tr/tc/r %}`` handling.
     Core properties: only the six docxtpl renders
     (``schema.reader.RENDERED_PROPERTIES``); the adapter renders them itself
     without autoescape for those strings (python-docx escapes on save),
     because docxtpl's autoescaped property render double-escapes
     (``&amp;amp;``, verified on 0.20.2).
  2. ``DocxTemplate.render(context, jinja_env, autoescape=True)`` over body,
     headers, footers, footnotes and core properties.
  3. Our override of ``render_footnotes`` so footnotes render exactly once
     whatever the number of sections (report 13 item 1).
  4. ``DocxTemplate.save(path)``.
docxtpl is vendored unmodified (LGPL); we subclass, never copy its code.

python-docx reads its default template from a path next to its own file;
inside ``coquill.pyz`` that path does not exist (R18). The adapter never calls
``docx.Document()`` without a path, and loads any package data it needs with
``importlib.resources``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coquill_engine.errors import not_implemented
from coquill_engine.schema.reader import TemplateSource


@dataclass
class Availability:
    can_read: bool
    can_render: bool
    missing: list[str] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)  # module -> version


def available() -> Availability:
    """Try to import lxml, docx, docxtpl (cached). Never raises."""
    missing: list[str] = []
    versions: dict[str, str] = {}
    for mod in ("lxml", "docx", "docxtpl"):
        try:
            m = __import__(mod)
            versions[mod] = str(getattr(m, "__version__", "?"))
        except Exception:  # noqa: BLE001 - any import failure means "missing"
            missing.append(mod)
    ok = not missing
    return Availability(can_read=ok, can_render=ok, missing=missing, versions=versions)


def read_template(path: Path) -> TemplateSource:
    """Read a .docx into a TemplateSource (DESIGN.md §4.2): for every part the
    renderer fills (body, headers, footers, footnotes, core properties) and for
    endnotes and comments (``rendered=False``), the compile-time text and the
    ParagraphFacts (gathered before patching). Also tracked-change kinds,
    comments flag, external attachedTemplate. Raises DependencyMissing,
    RefusedDocument (not a zip / encrypted / not OOXML)."""
    raise not_implemented("adapter.read_template")


def patch_xml(xml: str) -> str:
    """docxtpl's pre-processing of one part's XML (sole call site)."""
    raise not_implemented("adapter.patch_xml")


def render(template: Path, context: dict[str, Any], env: Any, out: Path) -> None:
    """Render once with the sandboxed ``env`` and save to ``out``.
    Refuses (RefusedDocument) a template with comments or tracked changes of
    any kind (ENG-15). Wraps Jinja errors: UndefinedError -> RenderError
    (names the field), SecurityError -> SandboxViolation."""
    raise not_implemented("adapter.render")
