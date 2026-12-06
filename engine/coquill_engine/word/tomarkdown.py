"""Markdown rendition of a .docx (DESIGN.md §27). zipfile + ElementTree only.

The reverse of ``word.fromtext``: a job whose template was handed over as
text gets its document back as text as well, beside the ``.docx``. Body
only. Headings come from the ``Heading1``..``Heading6`` styles, tables
become pipe tables (the first row is the header; a column's alignment is
that of its header cell), bold and italic runs become ``**`` and ``*``, a
line break stays a line break, a ``ListParagraph`` keeps its indent (and
follows the item before it without a blank line when that item has no space
after it), and an
empty paragraph in style ``Rule`` is ``---``. A literal ``*`` and a table
``|`` are escaped. A document that did not start as text converts on the
same rules, as far as they reach; nothing here is a claim of fidelity for
Word features Markdown lacks.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from coquill_engine.word.fromtext import INDENT_TWIPS
from coquill_engine.word.text import parse, wq

_HEADING = re.compile(r"^Heading([1-6])$")
_SKIP = {wq("del"), wq("moveFrom")}


def _on(rpr: ET.Element | None, name: str) -> bool:
    if rpr is None:
        return False
    el = rpr.find(wq(name))
    return el is not None and el.get(wq("val"), "true") not in ("0", "false")


def _runs(node: ET.Element, out: list[tuple[str, bool, bool]]) -> None:
    for child in node:
        if child.tag in _SKIP:
            continue
        if child.tag != wq("r"):
            _runs(child, out)
            continue
        rpr = child.find(wq("rPr"))
        bold, italic = _on(rpr, "b"), _on(rpr, "i")
        for piece in child:
            if piece.tag == wq("t"):
                text = piece.text or ""
            elif piece.tag in (wq("br"), wq("cr")):
                text = "\n"
            elif piece.tag == wq("tab"):
                text = "\t"
            else:
                continue
            if out and out[-1][1] == bold and out[-1][2] == italic:
                out[-1] = (out[-1][0] + text, bold, italic)
            else:
                out.append((text, bold, italic))


def _escape(text: str, cell: bool) -> str:
    text = text.replace("*", "\\*")
    if cell:
        text = text.replace("|", "\\|").replace("\n", " ")
    return text


def _mark(text: str, marker: str, cell: bool) -> str:
    """``text`` inside ``marker``, with the outer whitespace (and every line
    break) kept outside it: Markdown emphasis cannot start or end on a space."""
    if not marker:
        return _escape(text, cell)
    lines = []
    for line in text.split("\n"):
        core = line.strip()
        if not core:
            lines.append(line)
            continue
        lead = line[: len(line) - len(line.lstrip())]
        tail = line[len(line.rstrip()) :]
        lines.append(lead + marker + _escape(core, cell) + marker + tail)
    return "\n".join(lines)


def inline_md(p: ET.Element, *, cell: bool = False, plain_bold: bool = False) -> str:
    """Markdown for the runs of paragraph ``p``. ``plain_bold``: bold is not
    marked (a table header row is bold by being the header)."""
    runs: list[tuple[str, bool, bool]] = []
    _runs(p, runs)
    out = []
    for text, bold, italic in runs:
        marker = ("**" if bold and not plain_bold else "") + ("*" if italic else "")
        out.append(_mark(text, marker, cell))
    return "".join(out)


def _style(p: ET.Element) -> str:
    el = p.find("%s/%s" % (wq("pPr"), wq("pStyle")))
    return el.get(wq("val"), "") if el is not None else ""


def _indent(p: ET.Element) -> int:
    el = p.find("%s/%s" % (wq("pPr"), wq("ind")))
    try:
        return int(el.get(wq("left"), "0")) // INDENT_TWIPS if el is not None else 0
    except ValueError:
        return 0


def _tight(p: ET.Element) -> bool:
    el = p.find("%s/%s" % (wq("pPr"), wq("spacing")))
    return el is not None and el.get(wq("after")) == "0"


def _align(p: ET.Element | None) -> str:
    el = p.find("%s/%s" % (wq("pPr"), wq("jc"))) if p is not None else None
    val = el.get(wq("val"), "") if el is not None else ""
    return {"center": ":---:", "right": "---:", "end": "---:", "left": ":---"}.get(
        val, "---"
    )


def _table(tbl: ET.Element) -> str:
    rows = [tr for tr in tbl if tr.tag == wq("tr")]
    lines: list[str] = []
    for r, tr in enumerate(rows):
        cells = [tc for tc in tr if tc.tag == wq("tc")]
        texts = [
            " ".join(
                t
                for t in (
                    inline_md(p, cell=True, plain_bold=(r == 0))
                    for p in tc.iter(wq("p"))
                )
                if t.strip()
            ).strip()
            for tc in cells
        ]
        lines.append("|" + "".join(f" {t} |" if t else " |" for t in texts))
        if r == 0:
            seps = [_align(next(tc.iter(wq("p")), None)) for tc in cells]
            lines.append("| " + " | ".join(seps) + " |")
    return "\n".join(lines)


def body_markdown(body: ET.Element) -> str:
    blocks: list[tuple[str, str]] = []  # (kind, text)
    for child in body:
        if child.tag == wq("tbl"):
            text = _table(child)
            if text:
                blocks.append(("table", text))
            continue
        if child.tag != wq("p"):
            continue
        style = _style(child)
        text = inline_md(child)
        m = _HEADING.match(style)
        if style == "Rule" and not text.strip():
            blocks.append(("rule", "---"))
        elif not text.strip():
            continue
        elif m:
            head = " ".join(text.split("\n"))
            blocks.append(("heading", "#" * int(m.group(1)) + " " + head.strip()))
        elif style == "ListParagraph":
            kind = "tight" if _tight(child) else "list"
            blocks.append((kind, " " * _indent(child) + text.strip()))
        else:
            blocks.append(("para", text.strip("\n")))
    out: list[str] = []
    for n, (kind, text) in enumerate(blocks):
        if n:
            tight = kind in ("list", "tight") and blocks[n - 1][0] == "tight"
            out.append("\n" if tight else "\n\n")
        out.append(text)
    return "".join(out) + "\n"


def docx_to_markdown(docx: Path) -> str:
    """Markdown for the body of ``docx``. Deterministic."""
    with zipfile.ZipFile(docx) as z:
        root = parse(z.read("word/document.xml"))
    body = root.find(wq("body"))
    return body_markdown(body if body is not None else root)
