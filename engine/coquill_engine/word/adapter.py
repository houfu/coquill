"""THE adapter to docxtpl and python-docx (ENG-20). Owner: WP-C1.

This module names exactly what the engine relies on from the rendering
library. It is the only module that imports ``docxtpl`` or ``docx``, and it
does so inside functions. The probe corpus runs against it as a conformance
suite (tests/unit/word/test_conformance.py).

What we rely on from docxtpl 0.20.2 (and nothing else):
  1. ``DocxTemplate.patch_xml(xml)`` -- the pre-processing: joins tags split
     across runs, straightens curly quotes in tags, ``{%p/tr/tc/r %}``
     handling. Pure string work; it reads no instance state.
  2. ``DocxTemplate.render(context, jinja_env, autoescape=True)``, which
     renders the body (``build_xml``), every header and footer related from
     the main part (once per relationship), then calls ``render_properties``
     and ``render_footnotes`` -- both overridden below.
  3. ``DocxTemplate.render_xml_part(xml, part, context, env)`` (called by our
     footnote override exactly as docxtpl's own does) and the generic
     python-docx ``Part._blob`` attribute it writes back to.
  4. ``DocxTemplate.save(path)``.
  5. From python-docx: ``Document(path)`` (always with a path, R6),
     ``part.package.iter_parts()``, ``part.content_type``,
     ``package.part_related_by(RT.CORE_PROPERTIES)`` and the
     ``core_properties`` string attributes; ``docx.opc.oxml.parse_xml`` to
     serialise a part the way docxtpl does (the only lxml use here, through
     python-docx's own parser).

Overrides (subclass ``_CoquillTemplate``; docxtpl is vendored unmodified,
LGPL, we subclass and never copy its code):
  * ``patch_xml``: upstream's, then :func:`unescape_tags`. Upstream turns
    ``&lt;``/``&gt;`` inside tags back into ``<``/``>`` but leaves ``&amp;``,
    ``&quot;`` and ``&apos;``, so ``{% if x == 'R&D' %}`` compared against the
    string ``R&amp;D`` (verifier F3). Reader and renderer share this one patch.
  * ``render_footnotes``: upstream loops over sections and re-renders every
    footnotes part once per section, so in a two-section document an answer
    is evaluated as a template (report 13 item 1). Ours renders each
    footnotes part exactly once.
  * ``render_properties``: upstream renders the six core properties with the
    autoescaping environment, so ``&`` is escaped by Jinja and again by
    python-docx on save (``&amp;amp;``). Ours renders only properties that
    hold a tag, inside ``{% autoescape false %}`` (same environment, no new
    one), and never touches ``core_properties`` when the package has no
    core part (python-docx would otherwise invent one with a wall-clock time).
"""

from __future__ import annotations

import functools
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coquill_engine.errors import (
    CoquillError,
    DependencyMissing,
    FileMissing,
    InternalError,
    RefusedDocument,
    RenderError,
    SandboxViolation,
)
from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import (
    RENDERED_PROPERTIES,
    PartSource,
    TemplateSource,
)
from coquill_engine.word import parts as _parts

FOOTNOTES_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
)
_HAS_TAG = re.compile(r"\{[{%#]")
_BLOCK = re.compile(r"<(w:p|w:tr|w:tc)(?=[\s>/])")
_MARKER = re.compile(r"<!--cqp:(\d+)-->")


@dataclass
class Availability:
    can_read: bool
    can_render: bool
    missing: list[str] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)  # module -> version


@functools.lru_cache(maxsize=1)
def available() -> Availability:
    """Try to import lxml, docx, docxtpl (cached). Never raises.

    Each dependency reports its own state: ``missing`` lists only modules
    that are not there. A module that is present but cannot import because
    another one is missing (python-docx and docxtpl need lxml) is not listed;
    its ``versions`` entry says ``present (needs lxml)``. ``can_read`` and
    ``can_render`` are True only when all three import."""
    import importlib.util

    missing: list[str] = []
    versions: dict[str, str] = {}
    ok = True
    for mod in ("lxml", "docx", "docxtpl"):
        try:
            m = __import__(mod)
            versions[mod] = str(getattr(m, "__version__", "?"))
            continue
        except ModuleNotFoundError as exc:
            ok = False
            needs = exc.name.split(".")[0] if exc.name else None
            if needs and needs != mod:
                try:
                    found = importlib.util.find_spec(mod) is not None
                except Exception:  # noqa: BLE001
                    found = False
                if found:
                    versions[mod] = f"present (needs {needs})"
                    continue
        except Exception:  # noqa: BLE001 - any other import failure
            ok = False
        missing.append(mod)
    return Availability(can_read=ok, can_render=ok, missing=missing, versions=versions)


def _require(needed_for: str) -> None:
    av = available()
    if av.missing or not av.can_read:
        what = av.missing or [
            f"{m} {v}" for m, v in av.versions.items() if v.startswith("present")
        ]
        raise DependencyMissing(
            f"{', '.join(what)} not available, so CoQuill cannot do {needed_for}",
            details={
                "missing": av.missing,
                "versions": av.versions,
                "needed_for": needed_for,
            },
        )


@functools.lru_cache(maxsize=1)
def _template_class() -> type:
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docxtpl import DocxTemplate

    class _CoquillTemplate(DocxTemplate):
        def patch_xml(self, src_xml):
            return unescape_tags(DocxTemplate.patch_xml(self, src_xml))

        def render_footnotes(self, context, jinja_env=None):  # noqa: D401
            if jinja_env is None:
                raise InternalError("render_footnotes needs the engine environment")
            for part in self.docx.part.package.iter_parts():
                if part.content_type != FOOTNOTES_CT:
                    continue
                blob = part.blob
                xml = blob.decode("utf-8") if isinstance(blob, bytes) else blob
                xml = self.patch_xml(xml)
                xml = self.render_xml_part(xml, part, context, jinja_env)
                part._blob = xml.encode("utf-8")

        def render_properties(self, context, jinja_env=None):
            if jinja_env is None:
                raise InternalError("render_properties needs the engine environment")
            try:
                self.docx.part.package.part_related_by(RT.CORE_PROPERTIES)
            except KeyError:
                return
            props = self.docx.core_properties
            for prop in RENDERED_PROPERTIES:
                name = prop.split(":", 1)[1]
                initial = getattr(props, name) or ""
                if not _HAS_TAG.search(initial):
                    continue
                tpl = jinja_env.from_string(
                    "{% autoescape false %}" + initial + "{% endautoescape %}"
                )
                value = tpl.render(context)
                try:
                    setattr(props, name, value)
                except ValueError as exc:  # python-docx's 255-character limit
                    raise RenderError(
                        f"document property {name} is too long after rendering "
                        f"({len(value)} characters; Word allows 255)",
                        details={"property": prop},
                    ) from exc

    return _CoquillTemplate


# ------------------------------------------------------------------ reading


def _open(path: Path):
    path = Path(path)
    if not path.is_file():
        raise FileMissing(
            f"template file not found: {path}", details={"path": str(path)}
        )
    try:
        z = _parts.open_docx(path)
        return z, _parts.package_facts(z)
    except _parts.PackageRefused as exc:
        raise RefusedDocument(
            f"{path.name}: {exc.reason}", details={"reason": exc.kind}
        ) from None


_IN_TAG = re.compile(r"(?<=\{[\{%#])(.*?)(?=[\}%#]\})", re.S)
_ENTITY = re.compile(r"&(amp|quot|apos|#\d+|#[xX][0-9a-fA-F]+);")
_ENTITIES = {"amp": "&", "quot": '"', "apos": "'"}


def _entity(m: re.Match) -> str:
    name = m.group(1)
    if name.startswith("#"):
        code = int(name[2:], 16) if name[1] in "xX" else int(name[1:])
        try:
            return chr(code)
        except (ValueError, OverflowError):
            return m.group(0)
    return _ENTITIES[name]


def unescape_tags(xml: str) -> str:
    """After docxtpl's pre-processing, the XML entities left inside tag
    delimiters (``&amp;``, ``&quot;``, ``&apos;`` and numeric references such
    as ``&#38;``; docxtpl itself unescapes
    only ``&lt;``/``&gt;``) are unescaped exactly once, so ``'R&D'`` in a tag
    is the Jinja string R&D (verifier F3). Used by the reader and the render
    path alike (``_CoquillTemplate.patch_xml``)."""
    return _IN_TAG.sub(lambda m: _ENTITY.sub(_entity, m.group(1)), xml)


def patch_xml(xml: str) -> str:
    """docxtpl's pre-processing of one part's XML plus :func:`unescape_tags`
    (the one patch both reading and rendering use)."""
    _require("reading a Word template")
    cls = _template_class()
    return cls.patch_xml(cls.__new__(cls), xml)


def compile_text(xml: str) -> tuple[str, int]:
    """The compile-time text of one part (DESIGN.md §4.2) and the number of
    paragraphs counted. Markers go in before ``patch_xml`` and become the
    newlines that put paragraph N on Jinja line N+1. ``<w:p/>`` counts."""
    out: list[str] = []
    last = 0
    count = 0
    for m in _BLOCK.finditer(xml):
        out.append(xml[last : m.start()])
        out.append(f"<!--cqp:{count}-->")
        if m.group(1) == "w:p":
            count += 1
        last = m.start()
    out.append(xml[last:])
    patched = patch_xml("".join(out))
    patched = patched.replace("\r", "").replace("\n", "")
    line = 1
    pieces: list[str] = []
    last = 0
    for m in _MARKER.finditer(patched):
        pieces.append(patched[last : m.start()])
        want = int(m.group(1)) + 1
        if want > line:
            pieces.append("\n" * (want - line))
            line = want
        last = m.end()
    pieces.append(patched[last:])
    return "".join(pieces), count


def _serialised(blob: bytes, story: Story) -> str:
    """The XML string docxtpl patches for this story: the lxml re-serialised
    body or header/footer, the raw decoded bytes for notes and comments."""
    if story in (Story.FOOTNOTES, Story.ENDNOTES, Story.COMMENTS):
        return blob.decode("utf-8")
    from docx.opc.oxml import parse_xml
    from docxtpl import DocxTemplate

    root = parse_xml(blob)
    if story is Story.BODY:
        body = root.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}body"
        )
        root = body if body is not None else root
    return DocxTemplate.xml_to_string(None, root)


def read_template(path: Path) -> TemplateSource:
    """Read a .docx into a TemplateSource (DESIGN.md §4.2): for every part the
    renderer fills (body, headers, footers, footnotes, core properties) and for
    endnotes and comments (``rendered=False``), the compile-time text and the
    ParagraphFacts (gathered before patching). Also tracked-change kinds,
    comments flag, external attachedTemplate. Raises DependencyMissing,
    RefusedDocument (not a zip / encrypted / not OOXML)."""
    _require("reading a Word template")
    path = Path(path)
    z, facts = _open(path)
    with z:
        data = path.read_bytes()
        source = TemplateSource(
            path=str(path),
            sha256=hashlib.sha256(data).hexdigest(),
            tracked_changes=list(facts.tracked_changes),
            comments=facts.comments,
            external_template=facts.external_template,
            reader="docxtpl",
        )
        stories = [_parts.StoryPart(facts.main, Story.BODY)] + facts.stories
        for sp in stories:
            blob = z.read(sp.part)
            try:
                paragraphs = _parts.paragraph_facts(blob, sp.part)
            except Exception as exc:  # ET.ParseError
                raise RefusedDocument(
                    f"{path.name}: {sp.part} is not well-formed XML ({exc})",
                    details={"reason": "xml", "part": sp.part},
                ) from None
            text, count = compile_text(_serialised(blob, sp.story))
            if count != len(paragraphs):
                raise RefusedDocument(
                    f"{path.name}: {sp.part} uses XML CoQuill cannot read "
                    f"(paragraph count {count} vs {len(paragraphs)}; a "
                    "non-standard namespace prefix?)",
                    details={"reason": "prefix", "part": sp.part},
                )
            source.parts.append(
                PartSource(
                    part=sp.part,
                    story=sp.story,
                    text=text,
                    rendered=sp.story not in (Story.ENDNOTES, Story.COMMENTS),
                    paragraphs=paragraphs,
                )
            )
        if facts.core is not None:
            props = _parts.core_properties(z.read(facts.core))
            text = "\n".join(
                p.raw_text.replace("\r", " ").replace("\n", " ") for p in props
            )
            source.parts.append(
                PartSource(
                    part=facts.core,
                    story=Story.DOCPROPS,
                    text=text,
                    rendered=True,
                    paragraphs=props,
                )
            )
        for name, fn in (
            (facts.custom, _parts.custom_properties),
            (facts.app, _parts.app_properties),
        ):
            if name is None:
                continue
            props = fn(z.read(name))
            text = "\n".join(
                p.raw_text.replace("\r", " ").replace("\n", " ") for p in props
            )
            source.parts.append(
                PartSource(
                    part=name,
                    story=Story.DOCPROPS,
                    text=text,
                    rendered=False,
                    paragraphs=props,
                )
            )
        covered = {p.part for p in source.parts} | {
            n for n in (facts.core, facts.custom, facts.app) if n
        }
        for name, props in _parts.stray_tags(z, covered):
            source.parts.append(
                PartSource(
                    part=name,
                    story=Story.OTHER,
                    text="\n".join(
                        f.raw_text.replace("\r", " ").replace("\n", " ") for f in props
                    ),
                    rendered=False,
                    paragraphs=props,
                )
            )
        # Put the core part after the footnotes and before endnotes/comments.
        source.parts.sort(
            key=lambda p: (
                0 if p.rendered else 1,
                1 if p.story is Story.DOCPROPS else 0,
            )
        )
    return source


# ---------------------------------------------------------------- rendering


def refusal(path: Path) -> RefusedDocument | None:
    """The ENG-15 refusal for this template, or None: comments or tracked
    changes of any kind (moves and formatting changes included)."""
    z, facts = _open(path)
    z.close()
    if facts.tracked_changes or facts.comments:
        what = []
        if facts.tracked_changes:
            what.append("tracked changes (" + ", ".join(facts.tracked_changes) + ")")
        if facts.comments:
            what.append("comments")
        return RefusedDocument(
            f"{Path(path).name} contains {' and '.join(what)}; accept or reject "
            "every change and delete every comment in Word, then save again",
            details={
                "reason": "revisions",
                "tracked_changes": list(facts.tracked_changes),
                "comments": facts.comments,
            },
        )
    return None


_UNDEFINED_NAME = re.compile(r"'([^']+)' is undefined|has no attribute '([^']+)'")


def render(template: Path, context: dict[str, Any], env: Any, out: Path) -> None:
    """Render once with the sandboxed ``env`` and save to ``out``.
    Refuses (RefusedDocument) a template with comments or tracked changes of
    any kind (ENG-15). Wraps Jinja errors: UndefinedError -> RenderError
    (names the field), SecurityError -> SandboxViolation."""
    if env is None:
        raise InternalError("adapter.render needs the engine's Jinja environment")
    _require("rendering a Word document")
    template = Path(template)
    out = Path(out)
    refused = refusal(template)
    if refused is not None:
        raise refused
    from jinja2.exceptions import (
        SecurityError,
        TemplateError,
        TemplateSyntaxError,
        UndefinedError,
    )

    tpl = _template_class()(str(template))
    saving = False
    try:
        tpl.render(context, env, autoescape=True)
        saving = True
        tpl.save(str(out))
    except CoquillError:
        _discard(out, saving)
        raise
    except SecurityError as exc:
        _discard(out, saving)
        raise SandboxViolation(
            "the template tried something the sandbox does not allow",
            details={"error": str(exc)},
        ) from None
    except UndefinedError as exc:
        _discard(out, saving)
        m = _UNDEFINED_NAME.search(str(exc))
        name = (m.group(1) or m.group(2)) if m else None
        raise RenderError(
            f"no value for {name}" if name else f"a value is missing: {exc}",
            details={"field": name, "error": str(exc)},
        ) from None
    except TemplateSyntaxError as exc:
        _discard(out, saving)
        raise RenderError(
            f"template syntax error: {exc.message}",
            details={"error": str(exc), "lineno": exc.lineno},
        ) from None
    except TemplateError as exc:
        _discard(out, saving)
        raise RenderError(
            f"render failed: {exc}", details={"error": str(exc)}
        ) from None
    except Exception as exc:  # noqa: BLE001 - XML errors, I/O
        _discard(out, saving)
        raise RenderError(
            f"render failed: {type(exc).__name__}: {exc}",
            details={"error": f"{type(exc).__name__}: {exc}"},
        ) from None


def _discard(out: Path, saving: bool) -> None:
    if saving:
        try:
            out.unlink()
        except FileNotFoundError:
            pass
