"""Part names, story classification and DOM facts. Stdlib only. Owner: WP-C1.

Everything here reads a .docx with ``zipfile`` and ``xml.etree.ElementTree``
and needs no native library, so the facts the compiler and the DOC lint use
(``ParagraphFacts``, package facts) do not depend on lxml and would serve an
ENG-16 reader unchanged. Nothing here writes XML (DESIGN.md §16 item 6).
"""

from __future__ import annotations

import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import RENDERED_PROPERTIES, ParagraphFacts

RENDERED_PARTS = re.compile(
    r"^word/(document|header\d*|footer\d*|footnotes)\.xml$|^docProps/core\.xml$"
)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
RT_OFFICE_DOCUMENT = _RT + "officeDocument"
RT_CORE = (
    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/"
    "core-properties"
)
RT_CUSTOM = _RT + "custom-properties"
RT_APP = _RT + "extended-properties"
RT_STORY = {
    _RT + "header": Story.HEADER,
    _RT + "footer": Story.FOOTER,
    _RT + "footnotes": Story.FOOTNOTES,
    _RT + "endnotes": Story.ENDNOTES,
    _RT + "comments": Story.COMMENTS,
}
RT_ATTACHED_TEMPLATE = _RT + "attachedTemplate"

CT_DOCUMENT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
CT_TEMPLATE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
)
CT_MACRO_PREFIX = "application/vnd.ms-word."

#: Every revision (tracked-change) element of WordprocessingML (ENG-15).
REVISION_ELEMENTS = frozenset(
    {
        "ins",
        "del",
        "moveFrom",
        "moveTo",
        "moveFromRangeStart",
        "moveFromRangeEnd",
        "moveToRangeStart",
        "moveToRangeEnd",
        "rPrChange",
        "pPrChange",
        "sectPrChange",
        "tblPrChange",
        "tblPrExChange",
        "tblGridChange",
        "trPrChange",
        "tcPrChange",
        "cellIns",
        "cellDel",
        "cellMerge",
        "numberingChange",
        "customXmlInsRangeStart",
        "customXmlInsRangeEnd",
        "customXmlDelRangeStart",
        "customXmlDelRangeEnd",
        "customXmlMoveFromRangeStart",
        "customXmlMoveFromRangeEnd",
        "customXmlMoveToRangeStart",
        "customXmlMoveToRangeEnd",
    }
)
_COMMENT_ANCHORS = frozenset({"commentRangeStart", "commentReference"})

#: core.xml element -> python-docx property name (docxtpl's names). The six
#: rendered ones come first, in RENDERED_PROPERTIES order.
CORE_PROPERTY_ELEMENTS: dict[str, tuple[str, str]] = {
    "author": ("http://purl.org/dc/elements/1.1/", "creator"),
    "comments": ("http://purl.org/dc/elements/1.1/", "description"),
    "identifier": ("http://purl.org/dc/elements/1.1/", "identifier"),
    "language": ("http://purl.org/dc/elements/1.1/", "language"),
    "subject": ("http://purl.org/dc/elements/1.1/", "subject"),
    "title": ("http://purl.org/dc/elements/1.1/", "title"),
    "category": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "category",
    ),
    "content_status": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "contentStatus",
    ),
    "keywords": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "keywords",
    ),
    "last_modified_by": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "lastModifiedBy",
    ),
    "last_printed": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "lastPrinted",
    ),
    "revision": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "revision",
    ),
    "version": (
        "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "version",
    ),
    "created": ("http://purl.org/dc/terms/", "created"),
    "modified": ("http://purl.org/dc/terms/", "modified"),
}


def story_of(part: str) -> Story:
    """``word/document.xml`` -> BODY, ``word/header2.xml`` -> HEADER, ..."""
    if part == "word/document.xml":
        return Story.BODY
    if re.match(r"^word/header\d*\.xml$", part):
        return Story.HEADER
    if re.match(r"^word/footer\d*\.xml$", part):
        return Story.FOOTER
    if part == "word/footnotes.xml":
        return Story.FOOTNOTES
    if part == "word/endnotes.xml":
        return Story.ENDNOTES
    if part == "word/comments.xml":
        return Story.COMMENTS
    if part.startswith("docProps/"):
        return Story.DOCPROPS
    return Story.OTHER


# --------------------------------------------------------------- the package


class PackageRefused(Exception):
    """Raised by :func:`open_docx` with a user-facing reason; the adapter
    turns it into ``RefusedDocument`` (parts.py stays free of engine errors
    so an ENG-16 reader can reuse it)."""

    def __init__(self, reason: str, kind: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.kind = kind


@dataclass
class StoryPart:
    part: str  # zip member name, e.g. "word/header1.xml"
    story: Story


@dataclass
class PackageFacts:
    """Package-level facts shared by the reader and the render refusal."""

    main: str
    stories: list[StoryPart] = field(default_factory=list)  # excludes body
    core: str | None = None
    custom: str | None = None  # docProps/custom.xml (never rendered)
    app: str | None = None  # docProps/app.xml (never rendered)
    tracked_changes: list[str] = field(default_factory=list)
    comments: bool = False
    external_template: str | None = None


def _natural(name: str) -> list[object]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def _rels_name(part: str) -> str:
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels")


def _read_rels(z: zipfile.ZipFile, part: str) -> list[tuple[str, str, str, bool]]:
    """(id, type, resolved target, external) for a part's relationships."""
    name = _rels_name(part) if part else "_rels/.rels"
    try:
        root = ET.fromstring(z.read(name))
    except KeyError:
        return []
    base = posixpath.dirname(part)
    out = []
    for rel in root.findall(f"{{{PKG_REL}}}Relationship"):
        target = rel.get("Target", "")
        external = rel.get("TargetMode", "") == "External"
        if not external:
            if target.startswith("/"):
                target = target[1:]
            else:
                target = posixpath.normpath(posixpath.join(base, target))
        out.append((rel.get("Id", ""), rel.get("Type", ""), target, external))
    return out


def _content_type(z: zipfile.ZipFile, part: str) -> str | None:
    try:
        root = ET.fromstring(z.read("[Content_Types].xml"))
    except KeyError:
        return None
    for ov in root.findall(f"{{{CT_NS}}}Override"):
        if ov.get("PartName", "").lstrip("/") == part:
            return ov.get("ContentType")
    ext = part.rsplit(".", 1)[-1].lower()
    for d in root.findall(f"{{{CT_NS}}}Default"):
        if d.get("Extension", "").lower() == ext:
            return d.get("ContentType")
    return None


def _is_local(target: str) -> bool:
    t = target.strip().lower()
    if t.startswith(("http:", "https:", "ftp:", "\\\\", "//")):
        return False
    if t.startswith("file://") and not t.startswith(("file:///", "file://localhost/")):
        return False  # file://server/share
    return True


def open_docx(path: Path) -> zipfile.ZipFile:
    """Open ``path`` as a .docx package or raise :class:`PackageRefused`."""
    with open(path, "rb") as fh:
        head = fh.read(8)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise PackageRefused(
            "the file is password-protected or an old .doc file; remove the "
            "password, or save it as .docx in Word",
            "encrypted_or_doc",
        )
    if not zipfile.is_zipfile(path):
        raise PackageRefused("the file is not a Word .docx document", "not_zip")
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:  # pragma: no cover - is_zipfile passed
        raise PackageRefused(f"the .docx archive is damaged ({exc})", "bad_zip")


def package_facts(z: zipfile.ZipFile) -> PackageFacts:
    """Locate the main document and its story parts; scan every Word XML part
    for revision elements and comments; resolve an external attachedTemplate.
    Raises :class:`PackageRefused` for a package that is not a .docx."""
    main = None
    core = custom = app = None
    for _rid, rtype, target, external in _read_rels(z, ""):
        if rtype == RT_OFFICE_DOCUMENT and not external:
            main = target
        elif rtype == RT_CORE and not external:
            core = target
        elif rtype == RT_CUSTOM and not external:
            custom = target
        elif rtype == RT_APP and not external:
            app = target
    names = set(z.namelist())
    if main is None or main not in names:
        raise PackageRefused(
            "the file is a zip archive but not a Word document", "no_main"
        )
    ctype = _content_type(z, main)
    if ctype == CT_TEMPLATE:
        raise PackageRefused(
            "the file is a Word template (.dotx); save it as a .docx document",
            "dotx",
        )
    if ctype and ctype.startswith(CT_MACRO_PREFIX):
        raise PackageRefused(
            "the file is macro-enabled (.docm); save it as a .docx document",
            "docm",
        )
    if ctype is not None and ctype != CT_DOCUMENT:
        raise PackageRefused(f"unexpected main part type {ctype}", "content_type")
    facts = PackageFacts(
        main=main,
        core=core if core in names else None,
        custom=custom if custom in names else None,
        app=app if app in names else None,
    )
    settings = None
    for _rid, rtype, target, external in _read_rels(z, main):
        story = RT_STORY.get(rtype)
        if story is not None and not external and target in names:
            facts.stories.append(StoryPart(target, story))
            if story is Story.COMMENTS:
                facts.comments = True
        elif rtype == _RT + "settings" and not external:
            settings = target
    order = {
        Story.HEADER: 0,
        Story.FOOTER: 1,
        Story.FOOTNOTES: 2,
        Story.ENDNOTES: 3,
        Story.COMMENTS: 4,
    }
    facts.stories.sort(key=lambda s: (order[s.story], _natural(s.part)))
    # Revision elements and comment anchors anywhere in the Word XML.
    tracked: set[str] = set()
    for name in sorted(names):
        if not (name.startswith("word/") and name.endswith(".xml")):
            continue
        try:
            for _ev, el in ET.iterparse(_member(z, name), events=("start",)):
                tag = el.tag
                if tag.startswith("{" + W + "}"):
                    local = tag[len(W) + 2 :]
                    if local in REVISION_ELEMENTS:
                        tracked.add(local)
                    elif local in _COMMENT_ANCHORS:
                        facts.comments = True
        except ET.ParseError as exc:
            raise PackageRefused(f"{name} is not well-formed XML ({exc})", "xml")
    facts.tracked_changes = sorted(tracked)
    if settings and settings in names:
        facts.external_template = _attached_template(z, settings)
    return facts


def _member(z: zipfile.ZipFile, name: str):
    return z.open(name)


def _attached_template(z: zipfile.ZipFile, settings: str) -> str | None:
    root = ET.fromstring(z.read(settings))
    at = root.find(f"{{{W}}}attachedTemplate")
    if at is None:
        return None
    rid = at.get(f"{{{R}}}id")
    for i, rtype, target, external in _read_rels(z, settings):
        if i == rid and rtype == RT_ATTACHED_TEMPLATE:
            if external and not _is_local(target):
                return target
    return None


# ------------------------------------------------------------ paragraph facts


def _w(local: str) -> str:
    return f"{{{W}}}{local}"


_P, _TBL, _TR, _TC, _SDT = _w("p"), _w("tbl"), _w("tr"), _w("tc"), _w("sdt")
_TXBX = _w("txbxContent")
_FALSE = {"0", "false", "off"}


def _on(el: ET.Element | None) -> bool:
    if el is None:
        return False
    return el.get(_w("val"), "true").lower() not in _FALSE


@dataclass
class _Ctx:
    cell: str | None = None
    cell_paragraphs: int = 0
    row_count: int = 0
    in_textbox: bool = False
    in_sdt: bool = False
    data_bound: bool = False


class _Walker:
    """One part, document order. Paragraph and table indices are global to
    the part; a paragraph's index is assigned at its start tag, so nested
    text-box paragraphs follow their owner (the order of ``<w:p`` starts)."""

    def __init__(self, stem: str) -> None:
        self.stem = stem
        self.paragraphs: list[ParagraphFacts] = []
        self.tables = 0
        self.fields: list[dict] = []  # open complex fields (stack)
        self._parts: list[list[str]] = []  # text buffers, per open paragraph

    # -- block level
    def container(self, el: ET.Element, path: str, ctx: _Ctx) -> None:
        counters = {"p": 0, "sdt": 0}
        self._children(el, path, ctx, counters)

    def _children(self, el, path, ctx, counters) -> None:
        for child in el:
            tag = child.tag
            if tag == _P:
                self.paragraph(child, f"{path}/p{counters['p']}", ctx)
                counters["p"] += 1
            elif tag == _TBL:
                self.table(child, path, ctx)
            elif tag == _SDT:
                k = counters["sdt"]
                counters["sdt"] += 1
                content = child.find(_w("sdtContent"))
                pr = child.find(_w("sdtPr"))
                bound = pr is not None and pr.find(_w("dataBinding")) is not None
                if content is not None:
                    sub = _Ctx(**vars(ctx))
                    sub.in_sdt = True
                    sub.data_bound = ctx.data_bound or bound
                    self.container(content, f"{path}/sdt{k}", sub)
            elif tag in (_w("sectPr"), _w("tblPr"), _w("tcPr"), _w("trPr")):
                continue
            else:  # body, customXml, ins/del wrappers, unknown: transparent
                self._children(child, path, ctx, counters)

    def table(self, tbl: ET.Element, path: str, ctx: _Ctx) -> None:
        ti = self.tables
        self.tables += 1
        rows = _collect(tbl, _TR, stop=(_TBL,))
        for ri, tr in enumerate(rows):
            cells = _collect(tr, _TC, stop=(_TBL, _TR))
            for ci, tc in enumerate(cells):
                sub = _Ctx(**vars(ctx))
                sub.cell = f"tbl{ti}/tr{ri}/tc{ci}"
                sub.cell_paragraphs = sum(1 for c in tc if c.tag == _P)
                sub.row_count = len(rows)
                self.container(tc, f"{path}/tbl{ti}/tr{ri}/tc{ci}", sub)

    # -- paragraph level
    def paragraph(self, p: ET.Element, path: str, ctx: _Ctx) -> None:
        facts = ParagraphFacts(index=len(self.paragraphs), path=path, raw_text="")
        self.paragraphs.append(facts)
        facts.cell = ctx.cell
        facts.cell_paragraphs = ctx.cell_paragraphs
        facts.row_count = ctx.row_count
        facts.in_textbox = ctx.in_textbox
        facts.in_content_control = ctx.in_sdt
        facts.data_bound = ctx.data_bound
        ppr = p.find(_w("pPr"))
        if ppr is not None:
            style = ppr.find(_w("pStyle"))
            if style is not None:
                facts.style = style.get(_w("val"))
            num = ppr.find(_w("numPr"))
            if num is not None:
                nid = num.find(_w("numId"))
                facts.numbered = nid is None or nid.get(_w("val")) != "0"
            facts.has_sectpr = ppr.find(_w("sectPr")) is not None
        buf: list[str] = []
        self._parts.append(buf)
        state = {"txbx": 0, "facts": facts, "path": path, "ctx": ctx}
        self.inline(p, state, hidden=False)
        self._parts.pop()
        facts.raw_text = "".join(buf)
        # Field results still open at the paragraph end extend to its end.
        for f in self.fields:
            if f["facts"] is facts and f["in_result"] and f["span"] is not None:
                f["span"][1] = len(facts.raw_text)
        _merge(facts.in_field_result)
        _merge(facts.hidden_spans)

    def _pos(self) -> int:
        return sum(len(s) for s in self._parts[-1])

    def _text(self, text: str, state, hidden: bool) -> None:
        if not text:
            return
        facts = state["facts"]
        start = self._pos()
        self._parts[-1].append(text)
        end = start + len(text)
        if hidden:
            facts.hidden_spans.append([start, end])
        if any(f["in_result"] for f in self.fields):
            facts.in_field_result.append([start, end])
            for f in self.fields:
                if f["in_result"] and f["facts"] is facts and f["span"] is not None:
                    f["span"][1] = end

    def _begin_field(self, instr: str, state, in_result: bool) -> dict:
        facts = state["facts"]
        pos = self._pos()
        entry = {"type": "", "target": None, "instr": "", "span": [pos, pos]}
        facts.fields.append(entry)
        f = {
            "entry": entry,
            "facts": facts,
            "instr": instr,
            "in_result": in_result,
            "span": entry["span"],
        }
        self.fields.append(f)
        if instr:
            _set_instr(entry, instr)
        return f

    def inline(self, el: ET.Element, state, hidden: bool) -> None:
        facts = state["facts"]
        for child in el:
            tag = child.tag
            if not tag.startswith("{" + W + "}"):
                self.inline(child, state, hidden)  # mc:, wps:, v:, a: wrappers
                continue
            local = tag[len(W) + 2 :]
            if local in ("pPr", "rPr", "delText", "delInstrText", "sectPr"):
                continue
            if local == "r":
                rpr = child.find(_w("rPr"))
                h = hidden or (
                    rpr is not None
                    and (_on(rpr.find(_w("vanish"))) or _on(rpr.find(_w("specVanish"))))
                )
                self.inline(child, state, h)
            elif local == "t":
                self._text(child.text or "", state, hidden)
            elif local == "tab":
                self._text("\t", state, hidden)
            elif local in ("br", "cr"):
                self._text("\n", state, hidden)
            elif local == "fldChar":
                kind = child.get(_w("fldCharType"))
                if kind == "begin":
                    self._begin_field("", state, in_result=False)
                elif kind == "separate" and self.fields:
                    f = self.fields[-1]
                    f["in_result"] = True
                    if f["facts"] is facts:
                        pos = self._pos()
                        f["span"][0] = f["span"][1] = pos
                    else:
                        f["span"] = None
                elif kind == "end" and self.fields:
                    self.fields.pop()
            elif local == "instrText":
                if self.fields and not self.fields[-1]["in_result"]:
                    f = self.fields[-1]
                    f["instr"] += child.text or ""
                    _set_instr(f["entry"], f["instr"])
            elif local == "fldSimple":
                f = self._begin_field(child.get(_w("instr"), ""), state, True)
                self.inline(child, state, hidden)
                if self.fields and self.fields[-1] is f:
                    self.fields.pop()
            elif local == "bookmarkStart":
                facts.anchors.append(
                    {
                        "kind": "bookmark",
                        "id": child.get(_w("id")),
                        "name": child.get(_w("name")),
                        "pos": self._pos(),
                    }
                )
            elif local == "bookmarkEnd":
                facts.anchors.append(
                    {
                        "kind": "bookmark",
                        "id": child.get(_w("id")),
                        "end": True,
                        "pos": self._pos(),
                    }
                )
            elif local in ("commentRangeStart", "commentRangeEnd", "commentReference"):
                role = {
                    "commentRangeStart": "start",
                    "commentRangeEnd": "end",
                    "commentReference": "reference",
                }[local]
                facts.anchors.append(
                    {
                        "kind": "comment",
                        "id": child.get(_w("id")),
                        "role": role,
                        "pos": self._pos(),
                    }
                )
            elif local in ("footnoteReference", "endnoteReference"):
                facts.anchors.append(
                    {
                        "kind": (
                            "footnote_ref"
                            if local == "footnoteReference"
                            else "endnote_ref"
                        ),
                        "id": child.get(_w("id")),
                        "pos": self._pos(),
                    }
                )
            elif local == "sdt":
                facts.in_content_control = True
                pr = child.find(_w("sdtPr"))
                if pr is not None and pr.find(_w("dataBinding")) is not None:
                    facts.data_bound = True
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self.inline(content, state, hidden)
            elif local == "txbxContent":
                k = state["txbx"]
                state["txbx"] += 1
                sub = _Ctx(**vars(state["ctx"]))
                sub.in_textbox = True
                self.container(child, f"{state['path']}/txbx{k}", sub)
            elif local == "p":  # a paragraph where we did not expect one
                sub = _Ctx(**vars(state["ctx"]))
                self.paragraph(child, f"{state['path']}/p", sub)
            elif local == "tbl":
                self.table(child, state["path"], state["ctx"])
            else:
                self.inline(child, state, hidden)


def _set_instr(entry: dict, instr: str) -> None:
    entry["instr"] = instr.strip()
    tokens = re.findall(r'"[^"]*"|\S+', instr)
    entry["type"] = tokens[0].upper() if tokens else ""
    entry["target"] = None
    for tok in tokens[1:]:
        if tok.startswith("\\"):
            break
        entry["target"] = tok.strip('"')
        break


def _collect(el: ET.Element, tag: str, stop: tuple[str, ...]) -> list[ET.Element]:
    """Descendants with ``tag`` reached without passing through ``stop`` tags
    (rows wrapped in sdt/customXml still count)."""
    out = []
    for child in el:
        if child.tag == tag:
            out.append(child)
        elif child.tag not in stop:
            out.extend(_collect(child, tag, stop))
    return out


def _merge(spans: list[list[int]]) -> None:
    spans.sort()
    merged: list[list[int]] = []
    for s in spans:
        if merged and s[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], s[1])
        else:
            merged.append(list(s))
    spans[:] = merged


def paragraph_facts(xml: bytes, part: str) -> list[ParagraphFacts]:
    """ParagraphFacts for every ``w:p`` of a story part, in document order
    (DESIGN.md §4.2), gathered from the DOM before any tag joining."""
    root = ET.fromstring(xml)
    stem = posixpath.basename(part).rsplit(".", 1)[0]
    walker = _Walker(stem)
    walker.container(root, stem, _Ctx())
    return walker.paragraphs


def core_properties(xml: bytes) -> list[ParagraphFacts]:
    """One ParagraphFacts per core property: the six docxtpl renders first
    (always present, possibly empty), then any other property in the file."""
    root = ET.fromstring(xml)
    found: dict[tuple[str, str], str] = {}
    order: list[tuple[str, str]] = []
    for child in root:
        if child.tag.startswith("{"):
            ns, local = child.tag[1:].split("}", 1)
        else:  # pragma: no cover - core.xml is always namespaced
            ns, local = "", child.tag
        found[(ns, local)] = child.text or ""
        order.append((ns, local))
    by_element = {v: k for k, v in CORE_PROPERTY_ELEMENTS.items()}
    names: list[tuple[str, str]] = []
    for prop in RENDERED_PROPERTIES:
        name = prop.split(":", 1)[1]
        names.append((name, found.get(CORE_PROPERTY_ELEMENTS[name], "")))
    rendered = {p.split(":", 1)[1] for p in RENDERED_PROPERTIES}
    others = []
    for key in order:
        name = by_element.get(key, key[1])
        if name in rendered:
            continue
        others.append((name, found[key]))
    known = list(CORE_PROPERTY_ELEMENTS)
    others.sort(key=lambda x: (known.index(x[0]) if x[0] in known else 99, x[0]))
    names.extend(others)
    return [
        ParagraphFacts(index=i, path=f"core:{name}", raw_text=value)
        for i, (name, value) in enumerate(names)
    ]


def custom_properties(xml: bytes) -> list[ParagraphFacts]:
    """One ParagraphFacts per custom property (``custom:<name>``), in file
    order. Never rendered: a tag here is DOC020."""
    root = ET.fromstring(xml)
    out = []
    for prop in root:
        name = prop.get("name") or "?"
        text = "".join(t for el in prop.iter() for t in [el.text or ""])
        out.append(ParagraphFacts(index=len(out), path=f"custom:{name}", raw_text=text))
    return out


def app_properties(xml: bytes) -> list[ParagraphFacts]:
    """One ParagraphFacts per extended (app.xml) property that holds text
    (``app:<Element>``), in file order. Never rendered."""
    root = ET.fromstring(xml)
    out = []
    for el in root:
        local = el.tag.split("}", 1)[-1]
        text = "".join(t.text or "" for t in el.iter())
        out.append(ParagraphFacts(index=len(out), path=f"app:{local}", raw_text=text))
    return out


# ------------------------------------------------- tags outside rendered parts

_TAGLIKE = re.compile(r"\{[{%#]|%7B(?:%7B|%25|%23)", re.I)


def _unquote(value: str) -> str:
    from urllib.parse import unquote

    return unquote(value) if "%" in value else value


def stray_tags(
    z: zipfile.ZipFile, covered: set[str]
) -> list[tuple[str, list[ParagraphFacts]]]:
    """Every XML part and relationships file not in ``covered`` that holds
    tag-like text (element text, attribute values, relationship targets,
    percent-encoded braces included): ``(part, facts)``, one ParagraphFacts
    per value (``path`` = ``<part>#<element>`` or ``#<element>@<attr>``,
    ``raw_text`` the decoded value). Nothing renders these parts; the reader
    surfaces them so lint refuses the tag (verifier F7)."""
    out = []
    for name in sorted(z.namelist()):
        if name in covered or not name.lower().endswith((".xml", ".rels")):
            continue
        data = z.read(name)
        if not (_TAGLIKE.search(data.decode("utf-8", "replace"))):
            continue
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            continue
        facts: list[ParagraphFacts] = []
        for el in root.iter():
            local = el.tag.split("}", 1)[-1] if isinstance(el.tag, str) else "?"
            if el.text and _TAGLIKE.search(el.text):
                facts.append(
                    ParagraphFacts(
                        index=len(facts), path=f"{name}#{local}", raw_text=el.text
                    )
                )
            for attr, value in el.attrib.items():
                if _TAGLIKE.search(value):
                    a = attr.split("}", 1)[-1]
                    facts.append(
                        ParagraphFacts(
                            index=len(facts),
                            path=f"{name}#{local}@{a}",
                            raw_text=_unquote(value),
                        )
                    )
        if facts:
            out.append((name, facts))
    return out
