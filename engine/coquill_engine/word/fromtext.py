"""A Word document from plain text or Markdown (DESIGN.md §27). Stdlib only.

A template or an earlier document that the user hands over as text (pasted,
or a ``.md``/``.txt`` file) is converted to ``.docx`` once, on the way in, so
that every later step (compile, tag, render, scrub, checks) runs on Word as
it does for any pack. Nothing here reads a ``.docx``; the reverse direction
(the Markdown rendition of an output) is ``word.tomarkdown``.

What is read, and what it becomes:

* ``#`` to ``######`` headings: a paragraph in style ``Heading1``..``Heading6``.
* A pipe table (a header row, a ``| --- |`` row, body rows): a ``w:tbl``. The
  alignment of each column (``:--``, ``:-:``, ``--:``) is kept as the
  paragraph alignment of its cells.
* A run of text lines: one paragraph, the lines joined by line breaks
  (``w:br``), which is how an address block or a signature block is written.
* A line that starts with a list marker (``-``, ``*``, ``+``, ``1.``, ``1)``,
  ``(a)``, ``a)``): its own paragraph in style ``ListParagraph``, indented by
  its leading spaces. The marker stays in the text exactly as typed, because
  the numbering of a legal document is part of its wording. An item with the
  next item on the very next line has no space after it (a tight list).
* ``**bold**`` and ``*italic*`` (asterisks only; an underscore is always a
  literal character), and ``\\`` before a punctuation character as an escape.
* A line holding only one block tag (``{% if %}``, ``{% for %}``, ``{% else %}``,
  ``{% endif %}``...): its own paragraph, rewritten to ``{%p ... %}`` so that
  the paragraph disappears from the output. A table row whose only content is
  one block tag is rewritten to ``{%tr ... %}``.
* ``---`` alone on a line: an empty paragraph in style ``Rule``.

A tag (``{{ }}``, ``{% %}``, ``{# #}``) is never split across runs and is
never read as Markdown: ``{{ a_b * c }}`` stays as typed.

The file is deterministic: fixed part order, fixed timestamps, no metadata.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_EPOCH = (1980, 1, 1, 0, 0, 0)
INDENT_TWIPS = 180  # one leading space of a list item
MAX_HEADING = 6

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_RULE = re.compile(r"^[ \t]{0,3}(?:-{3,}|\*{3,}|_{3,})[ \t]*$")
_LIST = re.compile(
    r"^([ \t]*)(?:[-*+]|\d{1,3}[.)]|\(?[A-Za-z]{1,3}\)|\(\d{1,3}\))[ \t]+\S"
)
_TABLE_SEP = re.compile(
    r"^[ \t]*\|?[ \t]*:?-{1,}:?[ \t]*(\|[ \t]*:?-{1,}:?[ \t]*)*\|?[ \t]*$"
)
_BLOCK_TAG = re.compile(r"^[ \t]*\{%-?[ \t]*(.*?)[ \t]*-?%\}[ \t]*$", re.S)
_TAG_OPEN = ("{{", "{%", "{#")
_TAG_CLOSE = {"{{": "}}", "{%": "%}", "{#": "#}"}
_ESCAPABLE = set("\\`*_{}[]()#+-.!|<>~")


@dataclass
class Span:
    """A stretch of text in one format. ``text`` may hold ``\\n`` (a line
    break) and whole tags."""

    text: str
    bold: bool = False
    italic: bool = False


@dataclass
class Block:
    """``kind``: heading | para | list | table | control | rule."""

    kind: str
    spans: list[Span] = field(default_factory=list)
    level: int = 0  # heading level, or the leading spaces of a list item
    rows: list[list[list[Span]]] = field(default_factory=list)  # table cells
    aligns: list[str] = field(default_factory=list)  # left | center | right | ""
    tight: bool = False  # a list item with the next item on the very next line


# --- inline -----------------------------------------------------------------


def _tag_end(text: str, start: int) -> int:
    """Index just past the tag opening at ``start``, or -1 when it never closes."""
    close = _TAG_CLOSE[text[start : start + 2]]
    end = text.find(close, start + 2)
    return -1 if end < 0 else end + 2


def inline(text: str) -> list[Span]:
    """Spans of ``text`` with ``**``/``*`` read as bold/italic. A marker that
    never closes is literal. Tags pass through whole."""
    out: list[Span] = []
    buf: list[str] = []
    bold = italic = False

    def flush() -> None:
        if buf:
            s = "".join(buf)
            if out and out[-1].bold == bold and out[-1].italic == italic:
                out[-1].text += s
            else:
                out.append(Span(s, bold, italic))
            buf.clear()

    i, n = 0, len(text)
    while i < n:
        two = text[i : i + 2]
        if two in _TAG_OPEN:
            end = _tag_end(text, i)
            if end > 0:
                buf.append(text[i:end])
                i = end
                continue
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] in _ESCAPABLE:
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "*":
            run = 2 if two == "**" else 1
            closing = bold if run == 2 else italic
            ahead = text[i + run : i + run + 1]
            behind = text[i - 1 : i] if i else ""
            if closing and behind and not behind.isspace():
                flush()
                if run == 2:
                    bold = False
                else:
                    italic = False
                i += run
                continue
            if (
                not closing
                and ahead
                and not ahead.isspace()
                and _closes(text, i + run, "*" * run)
            ):
                flush()
                if run == 2:
                    bold = True
                else:
                    italic = True
                i += run
                continue
        buf.append(ch)
        i += 1
    flush()
    return out


def _closes(text: str, start: int, marker: str) -> bool:
    """A closing ``marker`` exists after ``start``, outside any tag, preceded
    by a non-space character."""
    i, n = start, len(text)
    while i < n:
        two = text[i : i + 2]
        if two in _TAG_OPEN:
            end = _tag_end(text, i)
            if end > 0:
                i = end
                continue
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text.startswith(marker, i) and not text[i - 1].isspace():
            if marker == "*" and (text[i : i + 2] == "**"):
                i += 2  # a bold marker is not an italic close
                continue
            return True
        i += 1
    return False


# --- blocks -----------------------------------------------------------------


def _cells(line: str) -> list[str]:
    """Cells of one pipe-table line (``\\|`` is a literal bar; a bar inside a
    tag does not split)."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    cells: list[str] = []
    buf: list[str] = []
    i, n = 0, len(s)
    while i < n:
        two = s[i : i + 2]
        if two in _TAG_OPEN:
            end = _tag_end(s, i)
            if end > 0:
                buf.append(s[i:end])
                i = end
                continue
        if s[i] == "\\" and i + 1 < n and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if s[i] == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(s[i])
        i += 1
    last = "".join(buf).strip()
    if last or not line.rstrip().endswith("|"):
        cells.append(last)
    return cells


def _align(cell: str) -> str:
    c = cell.strip()
    left, right = c.startswith(":"), c.endswith(":")
    if left and right:
        return "center"
    if right:
        return "right"
    if left:
        return "left"
    return ""


def _is_table_start(lines: list[str], i: int) -> bool:
    return (
        i + 1 < len(lines)
        and "|" in lines[i]
        and bool(_TABLE_SEP.match(lines[i + 1]))
        and "-" in lines[i + 1]
        and len(_cells(lines[i])) == len(_cells(lines[i + 1]))
    )


def _control(line: str) -> str | None:
    """The block tag that is the whole of ``line``, or None."""
    m = _BLOCK_TAG.match(line)
    if not m or "%}" in m.group(1) or "{%" in m.group(1):
        return None
    return m.group(1)


def parse(text: str) -> list[Block]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    lines = [ln.rstrip() for ln in text.split("\n")]
    blocks: list[Block] = []
    para: list[str] = []

    def end_para() -> None:
        if para:
            blocks.append(Block("para", inline("\n".join(para))))
            para.clear()

    i = 0
    gap = True  # a blank line (or the start) precedes the current line
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            end_para()
            gap = True
            i += 1
            continue
        was_gap, gap = gap, False
        tag = _control(line)
        if tag is not None:
            end_para()
            blocks.append(Block("control", [Span("{%%p %s %%}" % tag)]))
            i += 1
            continue
        m = _HEADING.match(line)
        if m:
            end_para()
            blocks.append(Block("heading", inline(m.group(2)), level=len(m.group(1))))
            i += 1
            continue
        if _RULE.match(line) and not para:
            blocks.append(Block("rule"))
            i += 1
            continue
        if _is_table_start(lines, i):
            end_para()
            aligns = [_align(c) for c in _cells(lines[i + 1])]
            rows = [_cells(lines[i])]
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            width = len(aligns)
            table = Block("table", aligns=aligns)
            for row in rows:
                row = (row + [""] * width)[:width]
                filled = [c for c in row if c]
                only = _control(filled[0]) if len(filled) == 1 else None
                if only is not None:
                    row = ["{%%tr %s %%}" % only] + [""] * (width - 1)
                    table.rows.append([[Span(c)] if c else [] for c in row])
                else:
                    table.rows.append([inline(c) for c in row])
            blocks.append(table)
            continue
        m = _LIST.match(line)
        if m:
            end_para()
            indent = len(m.group(1).expandtabs(4))
            if blocks and blocks[-1].kind == "list" and not was_gap:
                blocks[-1].tight = True
            blocks.append(Block("list", inline(line.strip()), level=indent))
            i += 1
            continue
        para.append(line.strip())
        i += 1
    end_para()
    return blocks


# --- WordprocessingML -------------------------------------------------------


def _run(span: Span) -> str:
    props = ("<w:b/>" if span.bold else "") + ("<w:i/>" if span.italic else "")
    rpr = "<w:rPr>%s</w:rPr>" % props if props else ""
    out: list[str] = []
    for n, piece in enumerate(span.text.split("\n")):
        inner = "<w:br/>" if n else ""
        if piece:
            inner += '<w:t xml:space="preserve">%s</w:t>' % escape(piece)
        if inner:
            out.append("<w:r>%s%s</w:r>" % (rpr, inner))
    return "".join(out)


def _paragraph(
    spans: list[Span],
    style: str = "",
    align: str = "",
    indent: int = 0,
    tight: bool = False,
):
    ppr = ""
    if style:
        ppr += '<w:pStyle w:val="%s"/>' % style
    if tight:
        ppr += '<w:spacing w:after="0"/>'
    if indent:
        ppr += '<w:ind w:left="%d"/>' % indent
    if align:
        ppr += '<w:jc w:val="%s"/>' % align
    if ppr:
        ppr = "<w:pPr>%s</w:pPr>" % ppr
    return "<w:p>%s%s</w:p>" % (ppr, "".join(_run(s) for s in spans))


def _table(block: Block) -> str:
    width = max(1, len(block.aligns))
    col = 9000 // width
    grid = "".join('<w:gridCol w:w="%d"/>' % col for _ in range(width))
    rows: list[str] = []
    for r, row in enumerate(block.rows):
        cells: list[str] = []
        for c, spans in enumerate(row):
            if r == 0:
                spans = [Span(s.text, True, s.italic) for s in spans]
            cells.append(
                '<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>'
                % (col, _paragraph(spans, align=block.aligns[c]))
            )
        head = "<w:trPr><w:tblHeader/></w:trPr>" if r == 0 else ""
        rows.append("<w:tr>%s%s</w:tr>" % (head, "".join(cells)))
    return (
        '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/>'
        '<w:tblW w:w="0" w:type="auto"/></w:tblPr>'
        "<w:tblGrid>%s</w:tblGrid>%s</w:tbl>" % (grid, "".join(rows))
    )


def document_xml(blocks: list[Block]) -> str:
    body: list[str] = []
    for n, b in enumerate(blocks):
        if b.kind == "heading":
            body.append(_paragraph(b.spans, "Heading%d" % min(b.level, MAX_HEADING)))
        elif b.kind == "list":
            body.append(
                _paragraph(
                    b.spans,
                    "ListParagraph",
                    indent=b.level * INDENT_TWIPS,
                    tight=b.tight,
                )
            )
        elif b.kind == "rule":
            body.append(_paragraph([], "Rule"))
        elif b.kind == "table":
            body.append(_table(b))
            nxt = blocks[n + 1].kind if n + 1 < len(blocks) else ""
            if nxt in ("table", ""):
                body.append("<w:p/>")  # Word needs a paragraph after a table
        else:  # para, control
            body.append(_paragraph(b.spans))
    if not body:
        body.append("<w:p/>")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="%s"><w:body>%s'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>" % (W_NS, "".join(body))
    )


def _heading_style(level: int) -> str:
    size = {1: 32, 2: 28, 3: 24, 4: 22, 5: 22, 6: 22}[level]
    extra = "<w:i/>" if level > 4 else ""
    return (
        '<w:style w:type="paragraph" w:styleId="Heading%d">'
        '<w:name w:val="heading %d"/><w:basedOn w:val="Normal"/>'
        '<w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/>'
        '<w:outlineLvl w:val="%d"/></w:pPr>'
        '<w:rPr><w:b/>%s<w:sz w:val="%d"/></w:rPr></w:style>'
        % (level, level, level - 1, extra, size)
    )


def styles_xml() -> str:
    border = "".join(
        '<w:%s w:val="single" w:sz="4" w:space="0" w:color="auto"/>' % side
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:styles xmlns:w="%s">'
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>'
        '<w:sz w:val="22"/><w:lang w:val="en-SG"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="259" '
        'w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/></w:style>'
        "%s"
        '<w:style w:type="paragraph" w:styleId="ListParagraph">'
        '<w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Rule">'
        '<w:name w:val="Rule"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" '
        'w:color="auto"/></w:pBdr></w:pPr></w:style>'
        '<w:style w:type="table" w:default="1" w:styleId="TableNormal">'
        '<w:name w:val="Normal Table"/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>'
        "<w:tblCellMar>"
        '<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
        '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/>'
        "</w:tblCellMar></w:tblPr></w:style>"
        '<w:style w:type="table" w:styleId="TableGrid">'
        '<w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/>'
        "<w:tblPr><w:tblBorders>%s</w:tblBorders></w:tblPr></w:style>"
        "</w:styles>"
        % (
            W_NS,
            "".join(_heading_style(n) for n in range(1, MAX_HEADING + 1)),
            border,
        )
    )


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.'
    'openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.'
    'openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
    'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.'
    'org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
    'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.'
    'org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    "</Relationships>"
)


def docx_bytes(text: str) -> bytes:
    """The ``.docx`` for ``text``. The same text always gives the same bytes."""
    import io

    parts = [
        ("[Content_Types].xml", _CONTENT_TYPES),
        ("_rels/.rels", _RELS),
        ("word/document.xml", document_xml(parse(text))),
        ("word/_rels/document.xml.rels", _DOC_RELS),
        ("word/styles.xml", styles_xml()),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in parts:
            info = zipfile.ZipInfo(name, date_time=_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, content.encode("utf-8"))
    return buf.getvalue()


def has_tags(text: str) -> bool:
    """``text`` holds at least one ``{{ }}`` or ``{% %}`` tag."""
    return bool(re.search(r"\{\{.*?\}\}|\{%.*?%\}", text, re.S))


def write_docx(text: str, out: Path) -> None:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(docx_bytes(text))
