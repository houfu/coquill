"""Plain-text rendition of a .docx (§5.7: graders read text). Owner: WP-C2.
zipfile + ElementTree only.

Also holds the small stdlib XML helpers that ``structure`` and ``census``
share (reading parts, ordering story parts, paragraph text). Text here is
the *visible* text: inserted runs (``w:ins``, ``w:moveTo``) are included,
deleted text (``w:del``, ``w:moveFrom``, ``w:delText``) and field
instructions (``w:instrText``) are not, and a text box stored twice
(``mc:Choice`` + ``mc:Fallback``) is read once, from the Choice.
python-docx's ``.text`` is never used: it skips runs inside ``w:ins``
(DESIGN.md §16 item 5).
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V_NS = "urn:schemas-microsoft-com:vml"


def wq(local: str) -> str:
    return "{%s}%s" % (W_NS, local)


def local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def ns_of(tag: object) -> str:
    return tag[1:].split("}", 1)[0] if isinstance(tag, str) and "}" in tag else ""


def parse(data: bytes) -> ET.Element:
    return ET.fromstring(data)


def _natural(name: str) -> tuple:
    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name))


_STORY_RE = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")


def story_parts(names: list[str], *, comments: bool = False) -> list[str]:
    """Story parts in a fixed order: body, headers, footers, footnotes,
    endnotes (and comments when asked). Headers/footers sort naturally, so
    ``header10`` follows ``header2``."""
    present = [n for n in names if _STORY_RE.match(n)]
    if comments and "word/comments.xml" in names:
        present.append("word/comments.xml")

    def key(n: str) -> tuple:
        stem = n[len("word/") : -len(".xml")]
        rank = 9
        for i, prefix in enumerate(
            ("document", "header", "footer", "footnotes", "endnotes", "comments")
        ):
            if stem.startswith(prefix):
                rank = i
                break
        return (rank, _natural(stem))

    return sorted(present, key=key)


# Subtrees whose text is not visible text.
_SKIP = {
    wq("del"),
    wq("moveFrom"),
    wq("delText"),
    wq("instrText"),
    wq("delInstrText"),
    wq("pPr"),
    wq("rPr"),
    wq("tblPr"),
    wq("sectPr"),
    "{%s}Fallback" % MC_NS,
}


def _collect(el: ET.Element, out: list[str], boxes: list[ET.Element]) -> None:
    for child in el:
        tag = child.tag
        if tag in _SKIP:
            continue
        if tag == wq("t"):
            out.append(child.text or "")
        elif tag == wq("tab"):
            out.append("\t")
        elif tag in (wq("br"), wq("cr")):
            out.append("\n")
        elif tag == wq("noBreakHyphen"):
            out.append("-")
        elif tag == wq("txbxContent"):
            boxes.append(child)
        else:
            _collect(child, out, boxes)


def paragraph_text(p: ET.Element, boxes: list[ET.Element] | None = None) -> str:
    """Visible text of one ``w:p`` (text-box content excluded; appended to
    ``boxes`` when given)."""
    out: list[str] = []
    _collect(p, out, boxes if boxes is not None else [])
    return "".join(out)


def all_paragraphs(root: ET.Element) -> list[ET.Element]:
    """Every ``w:p`` in document order (nested tables, text boxes, and both
    copies of text-box content), the paragraph index of DESIGN.md §4.2."""
    return [el for el in root.iter(wq("p"))]


# --- block walk ------------------------------------------------------------

_CONTAINERS = {
    wq("sdt"),
    wq("sdtContent"),
    wq("customXml"),
    wq("ins"),
    wq("moveTo"),
    wq("smartTag"),
    "{%s}AlternateContent" % MC_NS,
    "{%s}Choice" % MC_NS,
}


def _block_lines(container: ET.Element) -> list[str]:
    lines: list[str] = []
    for child in container:
        tag = child.tag
        if tag == wq("p"):
            boxes: list[ET.Element] = []
            lines.append(paragraph_text(child, boxes))
            for box in boxes:
                lines.extend(_block_lines(box))
        elif tag == wq("tbl"):
            lines.extend(_table_lines(child))
        elif tag in _CONTAINERS:
            lines.extend(_block_lines(child))
    return lines


def _rows(tbl: ET.Element) -> list[ET.Element]:
    rows: list[ET.Element] = []
    for child in tbl:
        if child.tag == wq("tr"):
            rows.append(child)
        elif child.tag in _CONTAINERS:
            rows.extend(_rows(child))
    return rows


def _cells(tr: ET.Element) -> list[ET.Element]:
    cells: list[ET.Element] = []
    for child in tr:
        if child.tag == wq("tc"):
            cells.append(child)
        elif child.tag in _CONTAINERS:
            cells.extend(_cells(child))
    return cells


def _table_lines(tbl: ET.Element) -> list[str]:
    lines: list[str] = []
    for tr in _rows(tbl):
        cells = []
        for tc in _cells(tr):
            inner = [ln for ln in _block_lines(tc) if ln.strip()]
            cells.append(" ".join(ln.replace("\t", " ") for ln in inner))
        lines.append("\t".join(cells))
    return lines


def _note_lines(root: ET.Element, kind: str) -> list[str]:
    lines: list[str] = []
    for note in root:
        if note.tag != wq(kind):
            continue
        if note.get(wq("type")) in (
            "separator",
            "continuationSeparator",
            "continuationNotice",
        ):
            continue
        body = _block_lines(note)
        while body and not body[0].strip():
            body.pop(0)
        if not body:
            continue
        nid = note.get(wq("id"), "?")
        body[0] = "[%s] %s" % (nid, body[0].lstrip())
        lines.extend(body)
    return lines


def docx_to_text(docx: Path) -> str:
    """Body paragraphs in order, tables as tab-separated cells, then headers,
    footers and footnotes under ``--- header1 ---`` style separators. Line
    breaks -> \n, tabs -> \t. Deterministic (used by golden tests)."""
    with zipfile.ZipFile(docx) as z:
        names = z.namelist()
        chunks: list[str] = []
        for part in story_parts(names):
            root = parse(z.read(part))
            stem = part[len("word/") : -len(".xml")]
            if stem == "document":
                body = root.find(wq("body"))
                lines = _block_lines(body if body is not None else root)
                chunks.append("\n".join(lines))
                continue
            if stem in ("footnotes", "endnotes"):
                lines = _note_lines(root, stem[:-1])
            else:
                lines = _block_lines(root)
            if not any(ln.strip() for ln in lines):
                continue
            chunks.append("--- %s ---\n%s" % (stem, "\n".join(lines)))
    return "\n".join(chunks).rstrip("\n") + "\n"
