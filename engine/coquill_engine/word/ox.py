"""lxml facade for code that must *write* Word XML faithfully (authoring
tagger/redline/accept, metadata scrub, review-copy highlighting). Owner: WP-C2.

The only module that imports lxml. Everything here imports it lazily and
raises DependencyMissing(needed_for=...) when absent.

Why lxml and not ElementTree for writes (DESIGN.md §16 item 6): ElementTree
renames namespace prefixes (``w:`` becomes ``ns0:``) and drops unused
declarations, which breaks ``mc:Ignorable`` and makes Word refuse the file.
lxml keeps prefixes and declarations exactly.

Discipline (spike 2): every part that was not touched is written back
byte-for-byte with its original ``ZipInfo`` (name, order, timestamp,
compression), so a write is deterministic and a diff shows only real changes.
Touched parts are re-serialised with an XML declaration, UTF-8, standalone.

API as built::

    pkg = open_package(path)            # or Package(path)
    pkg.names()                         # part names in original zip order
    pkg.has(part) / pkg.read(part)      # bytes
    root = pkg.xml(part)                # lxml root (cached; mutate in place)
    pkg.set_xml(part, root)             # mark touched (re-serialised on save)
    pkg.write(part, data, content_type=None)   # add/replace raw bytes
    pkg.remove(part)                    # drop part + its rels + its override
    pkg.rels_part(part)                 # "word/_rels/document.xml.rels"
    pkg.relationships(part)             # [{"Id","Type","Target","TargetMode"}]
    pkg.remove_relationship(part, rid)
    pkg.resolve(part, target)           # rel target -> part name
    pkg.main_part()                     # "word/document.xml" (from _rels/.rels)
    pkg.content_type(part)              # override or default
    pkg.set_content_type(part, ctype)   # override
    pkg.save(out)                       # atomic-ish write to out
    q("w:p")                            # Clark name "{ns}p"
"""

from __future__ import annotations

import posixpath
import zipfile
from pathlib import Path
from typing import Any

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
    "custom": "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
    "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "v": "urn:schemas-microsoft-com:vml",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "xml": "http://www.w3.org/XML/1998/namespace",
}

CONTENT_TYPES = "[Content_Types].xml"
REL_HYPERLINK = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
)


def q(name: str) -> str:
    """``"w:p"`` -> ``"{http://...main}p"``."""
    prefix, _, local = name.partition(":")
    return "{%s}%s" % (NS[prefix], local)


def _etree() -> Any:
    try:
        from lxml import etree  # noqa: PLC0415 - lazy by design (R1, R2)
    except Exception as exc:  # noqa: BLE001
        from coquill_engine.errors import DependencyMissing

        raise DependencyMissing(
            "lxml is not available, so Word XML cannot be written",
            details={"missing": ["lxml"], "needed_for": "writing Word XML"},
        ) from exc
    return etree


def parse_xml(data: bytes) -> Any:
    """Parse bytes with lxml, keeping whitespace and refusing entities."""
    etree = _etree()
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, remove_blank_text=False, huge_tree=True
    )
    return etree.fromstring(data, parser)


def serialize(root: Any) -> bytes:
    etree = _etree()
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def element(name: str, attrib: dict[str, str] | None = None, text: str | None = None):
    """New element; ``name`` and qualified attribute keys in ``prefix:local``
    form (keys without a prefix stay unqualified, e.g. ``Id`` in rels)."""
    etree = _etree()
    el = etree.Element(
        q(name), {(q(k) if ":" in k else k): v for k, v in (attrib or {}).items()}
    )
    if text is not None:
        el.text = text
    return el


def subelement(parent: Any, name: str, attrib: dict[str, str] | None = None):
    el = element(name, attrib)
    parent.append(el)
    return el


def c14n(el: Any) -> bytes:
    """Canonical XML (C14N 1.0) of an element, for equality checks."""
    etree = _etree()
    return etree.tostring(el, method="c14n")


def tostring(el: Any) -> str:
    etree = _etree()
    return etree.tostring(el, encoding="unicode")


def localname(el: Any) -> str:
    tag = el.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def is_element(el: Any) -> bool:
    return isinstance(el.tag, str)


class Package:
    """An opened .docx: ``parts`` maps part name -> bytes; ``xml(name)``
    parses lazily with lxml; ``save(path)`` writes every untouched part
    byte-for-byte and touched parts re-serialised (spike 2 discipline)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.parts: dict[str, bytes] = {}
        self._infos: dict[str, zipfile.ZipInfo] = {}
        self._order: list[str] = []
        self._roots: dict[str, Any] = {}
        self._dirty: set[str] = set()
        with zipfile.ZipFile(self.path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                self.parts[info.filename] = z.read(info.filename)
                self._infos[info.filename] = info
                self._order.append(info.filename)

    # -- parts -------------------------------------------------------------

    def names(self) -> list[str]:
        return [n for n in self._order if n in self.parts]

    def has(self, part: str) -> bool:
        return part in self.parts

    def read(self, part: str) -> bytes:
        if part in self._dirty and part in self._roots:
            return serialize(self._roots[part])
        return self.parts[part]

    def xml(self, part: str) -> Any:
        if part not in self._roots:
            self._roots[part] = parse_xml(self.parts[part])
        return self._roots[part]

    def set_xml(self, part: str, root: Any) -> None:
        self._roots[part] = root
        self._dirty.add(part)
        if part not in self.parts:
            self.parts[part] = b""
            self._order.append(part)

    def write(self, part: str, data: bytes, content_type: str | None = None) -> None:
        if part not in self.parts:
            self._order.append(part)
        self.parts[part] = data
        self._roots.pop(part, None)
        self._dirty.discard(part)
        if content_type:
            self.set_content_type(part, content_type)

    def remove(self, part: str) -> None:
        """Remove a part, its own ``.rels`` part, its content-type override and
        every relationship (in any ``.rels``) that points at it."""
        if part not in self.parts:
            return
        for name in list(self.parts):
            if not name.endswith(".rels"):
                continue
            src = _source_of_rels(name)
            for rel in self.relationships_of_rels(name):
                if rel.get("TargetMode") == "External":
                    continue
                if self._resolve_from(src, rel["Target"]) == part:
                    self._remove_rel_in(name, rel["Id"])
        self.parts.pop(part, None)
        self._roots.pop(part, None)
        self._dirty.discard(part)
        rels = self.rels_part(part)
        if rels in self.parts:
            self.parts.pop(rels)
            self._roots.pop(rels, None)
            self._dirty.discard(rels)
        self._remove_override(part)

    # -- relationships -----------------------------------------------------

    @staticmethod
    def rels_part(part: str) -> str:
        """``word/document.xml`` -> ``word/_rels/document.xml.rels``; ``""``
        (the package) -> ``_rels/.rels``."""
        if not part:
            return "_rels/.rels"
        head, tail = posixpath.split(part)
        return posixpath.join(head, "_rels", tail + ".rels")

    def relationships_of_rels(self, rels: str) -> list[dict[str, str]]:
        if rels not in self.parts:
            return []
        root = self.xml(rels)
        return [dict(el.attrib) for el in root if el.tag == q("pr:Relationship")]

    def relationships(self, part: str) -> list[dict[str, str]]:
        return self.relationships_of_rels(self.rels_part(part))

    def remove_relationship(self, part: str, rid: str) -> None:
        self._remove_rel_in(self.rels_part(part), rid)

    def _remove_rel_in(self, rels: str, rid: str) -> None:
        if rels not in self.parts:
            return
        root = self.xml(rels)
        for el in list(root):
            if el.tag == q("pr:Relationship") and el.get("Id") == rid:
                root.remove(el)
                self.set_xml(rels, root)

    def resolve(self, part: str, target: str) -> str:
        return self._resolve_from(part, target)

    @staticmethod
    def _resolve_from(source: str, target: str) -> str:
        if target.startswith("/"):
            return target.lstrip("/")
        base = posixpath.dirname(source)
        return posixpath.normpath(posixpath.join(base, target))

    def main_part(self) -> str:
        for rel in self.relationships(""):
            if rel.get("Type", "").endswith("/officeDocument"):
                return self._resolve_from("", rel["Target"])
        return "word/document.xml"

    # -- content types -----------------------------------------------------

    def content_type(self, part: str) -> str | None:
        if CONTENT_TYPES not in self.parts:
            return None
        root = self.xml(CONTENT_TYPES)
        for el in root:
            if el.tag == q("ct:Override") and el.get("PartName") == "/" + part:
                return el.get("ContentType")
        ext = part.rsplit(".", 1)[-1].lower()
        for el in root:
            if el.tag == q("ct:Default") and el.get("Extension", "").lower() == ext:
                return el.get("ContentType")
        return None

    def set_content_type(self, part: str, ctype: str) -> None:
        etree = _etree()
        root = self.xml(CONTENT_TYPES)
        for el in root:
            if el.tag == q("ct:Override") and el.get("PartName") == "/" + part:
                el.set("ContentType", ctype)
                self.set_xml(CONTENT_TYPES, root)
                return
        el = etree.SubElement(root, q("ct:Override"))
        el.set("PartName", "/" + part)
        el.set("ContentType", ctype)
        self.set_xml(CONTENT_TYPES, root)

    def _remove_override(self, part: str) -> None:
        if CONTENT_TYPES not in self.parts:
            return
        root = self.xml(CONTENT_TYPES)
        for el in list(root):
            if el.tag == q("ct:Override") and el.get("PartName") == "/" + part:
                root.remove(el)
                self.set_xml(CONTENT_TYPES, root)

    # -- save --------------------------------------------------------------

    def save(self, out: Path) -> None:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        names = self.names()
        # [Content_Types].xml first, as Word writes it.
        if CONTENT_TYPES in names:
            names.remove(CONTENT_TYPES)
            names.insert(0, CONTENT_TYPES)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name in names:
                data = self.read(name)
                info = self._infos.get(name)
                if info is not None:
                    zi = zipfile.ZipInfo(name, date_time=info.date_time)
                    zi.compress_type = info.compress_type
                    zi.external_attr = info.external_attr
                    zi.create_system = info.create_system
                else:
                    zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, data)
        tmp.replace(out)


def _source_of_rels(rels: str) -> str:
    """``word/_rels/document.xml.rels`` -> ``word/document.xml``."""
    head, tail = posixpath.split(rels)
    parent = posixpath.dirname(head)
    return posixpath.join(parent, tail[: -len(".rels")]) if tail != ".rels" else ""


def open_package(path: Path) -> Package:
    """Open a .docx for faithful editing. Raises DependencyMissing when lxml is
    absent (checked up front so the caller fails before doing any work)."""
    _etree()
    return Package(Path(path))
