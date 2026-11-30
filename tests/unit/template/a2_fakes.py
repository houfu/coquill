"""Fake TemplateSource objects for WP-A2 tests, in the §4.2 text form.

``part(paragraphs)`` takes one string per Word paragraph (its raw text, as an
author typed it) and emulates the reader: each paragraph becomes one line of
XML-shaped compile-time text (line N+1 = paragraph N); a paragraph holding a
``{%p``/``{%tr``/``{%tc`` tag is replaced by the bare ``{% ... %}`` tag, as
docxtpl's ``patch_xml`` does; Word's smart quotes inside tags are made
straight (docxtpl ``clean_tags``). ``raw_text`` keeps the original.
"""

from __future__ import annotations

import hashlib
import re

from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import (
    RENDERED_PROPERTIES,
    ParagraphFacts,
    PartSource,
    TemplateSource,
)

_BLOCK = re.compile(r"\{%(p|tr|tc)\s(.*?)%\}", re.S)
_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})


def _clean(line: str) -> str:
    return re.sub(
        r"(?<=\{[\{%])(.*?)(?=[\}%]\})", lambda m: m.group(0).translate(_QUOTES), line
    )


def _xml(text: str) -> str:
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f'<w:p><w:r><w:t xml:space="preserve">{esc}</w:t></w:r></w:p>'


def part(
    paragraphs: list[str],
    *,
    name: str = "word/document.xml",
    story: Story = Story.BODY,
    rendered: bool = True,
    styles: dict[int, str] | None = None,
    xml: bool = True,
) -> PartSource:
    lines: list[str] = []
    facts: list[ParagraphFacts] = []
    for i, raw in enumerate(paragraphs):
        m = _BLOCK.search(raw)
        if m:
            line = "{% " + m.group(2).strip() + " %}"
        else:
            line = _xml(raw) if xml else raw
            # escaping inside tags is undone by docxtpl's clean_tags
            line = re.sub(
                r"\{[\{%].*?[\}%]\}",
                lambda mm: mm.group(0).replace("&lt;", "<").replace("&gt;", ">"),
                line,
            )
        lines.append(_clean(line))
        facts.append(
            ParagraphFacts(
                index=i,
                path=f"{name.rsplit('/', 1)[-1].removesuffix('.xml')}/p{i}",
                raw_text=raw,
                style=(styles or {}).get(i),
            )
        )
    return PartSource(
        part=name,
        story=story,
        text="\n".join(lines),
        rendered=rendered,
        paragraphs=facts,
    )


def props(values: dict[str, str]) -> PartSource:
    """docProps/core.xml: one paragraph per property, rendered six first."""
    order = list(RENDERED_PROPERTIES) + [
        k for k in values if k not in RENDERED_PROPERTIES
    ]
    lines = [values.get(k, "") for k in order]
    facts = [
        ParagraphFacts(index=i, path=k, raw_text=values.get(k, ""))
        for i, k in enumerate(order)
    ]
    return PartSource(
        part="docProps/core.xml",
        story=Story.DOCPROPS,
        text="\n".join(lines),
        paragraphs=facts,
    )


def source(*parts: PartSource, path: str = "template.docx") -> TemplateSource:
    h = hashlib.sha256("\0".join(p.text for p in parts).encode()).hexdigest()
    return TemplateSource(path=path, sha256=h, parts=list(parts))


def body(*paragraphs: str, **kw) -> TemplateSource:
    return source(part(list(paragraphs), **kw))


def make_docx(path, paragraphs, *, table=None, cell_paragraphs=None):
    """A real .docx for reader-level tests (vendored python-docx; tests only).

    ``paragraphs``: body paragraphs (before the table). ``table``: rows of cell
    texts, one paragraph per cell. ``cell_paragraphs``: one extra table of one
    cell holding these paragraphs."""
    import docx  # vendored; the engine never imports it outside word/

    doc = docx.Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, text in enumerate(row):
                t.cell(r, c).paragraphs[0].text = text
    if cell_paragraphs:
        t = doc.add_table(rows=1, cols=1)
        cell = t.cell(0, 0)
        cell.paragraphs[0].text = cell_paragraphs[0]
        for p in cell_paragraphs[1:]:
            cell.add_paragraph(p)
    doc.add_paragraph("End")
    doc.save(str(path))
    return path


def read_docx(path):
    from coquill_engine import word

    return word.reader_for()(path)
