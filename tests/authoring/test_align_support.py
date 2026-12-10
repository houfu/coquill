"""WP-H test helpers (no tests here): small fake ``ParagraphModel`` builders.

``model_from_docx`` is a stdlib stand-in for package G's extract: base view
(text inside ``w:ins`` skipped, ``w:delText`` kept), ids
``<source_id>/<part stem>/<index:04d>`` with ``body`` for the main part.
``model_from_texts`` builds a model from a list of strings, with optional
signals.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from coquill_engine.schema.authoring import Paragraph, ParagraphModel, Signal
from coquill_engine.schema.common import SourceLocation, Story

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REPO = Path(__file__).resolve().parents[2]
CORPUS = REPO / "tests" / "corpus"
SPIKE1 = sorted((CORPUS / "spike1" / "drafts").glob("*.docx"))
SPIKE2 = sorted((CORPUS / "spike2" / "precedents").glob("*.docx"))

_PARTS = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")


def _text(p: ET.Element) -> str:
    out: list[str] = []

    def walk(el: ET.Element, in_ins: bool) -> None:
        for ch in el:
            ins = in_ins or ch.tag == W + "ins"
            if ch.tag in (W + "t", W + "delText") and not ins:
                out.append(ch.text or "")
            elif ch.tag == W + "tab" and not ins:
                out.append("\t")
            elif ch.tag == W + "p":
                continue  # nested paragraphs (text boxes) are their own
            else:
                walk(ch, ins)

    walk(p, False)
    return "".join(out)


def model_from_docx(path: Path, source_id: str) -> ParagraphModel:
    data = Path(path).read_bytes()
    z = zipfile.ZipFile(path)
    names = sorted(n for n in z.namelist() if _PARTS.match(n))
    names.sort(key=lambda n: (0 if "document" in n else 1, n))
    paras = []
    for name in names:
        stem = name.rsplit("/", 1)[-1].removesuffix(".xml")
        seg = "body" if stem == "document" else stem
        story = {
            "body": Story.BODY,
            "footnotes": Story.FOOTNOTES,
            "endnotes": Story.ENDNOTES,
        }.get(seg, Story.HEADER if seg.startswith("header") else Story.FOOTER)
        root = ET.fromstring(z.read(name))
        for k, p in enumerate(root.iter(W + "p")):
            paras.append(
                Paragraph(
                    id=f"{source_id}/{seg}/{k:04d}",
                    location=SourceLocation(
                        part=name, story=story, paragraph=k, source_id=source_id
                    ),
                    text=_text(p),
                )
            )
    return ParagraphModel(
        source_id=source_id,
        source_sha256=hashlib.sha256(data).hexdigest(),
        paragraphs=paras,
    )


def model_from_texts(
    source_id: str, texts: list[str], signals: dict[int, list[Signal]] | None = None
) -> ParagraphModel:
    paras = []
    for k, t in enumerate(texts):
        paras.append(
            Paragraph(
                id=f"{source_id}/body/{k:04d}",
                location=SourceLocation(
                    part="word/document.xml",
                    story=Story.BODY,
                    paragraph=k,
                    source_id=source_id,
                ),
                text=t,
                signals=list((signals or {}).get(k, [])),
            )
        )
    return ParagraphModel(
        source_id=source_id,
        source_sha256=hashlib.sha256("\n".join(texts).encode()).hexdigest(),
        paragraphs=paras,
    )


def bracket(text: str, literal: str, shape: str = "blank", kind="bracket") -> Signal:
    s = text.index(literal)
    return Signal(kind=kind, span=[s, s + len(literal)], text=literal, shape=shape)


def build_real(path: Path, source_id: str) -> ParagraphModel:
    """Package G's extract (``build_model``) on a corpus file."""
    from coquill_engine.authoring.extract import build_model

    data = Path(path).read_bytes()
    return build_model(Path(path), source_id, hashlib.sha256(data).hexdigest())


def make_ws(tmp_path: Path, models: list[ParagraphModel], names=None):
    """A fake workspace handle: ``.dir``, ``.record``, ``.id``; extract files
    written as package G writes them."""
    from types import SimpleNamespace

    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import SourceRecord, Workspace

    d = tmp_path / "authoring" / "pack"
    (d / "extract").mkdir(parents=True, exist_ok=True)
    sources = []
    for k, m in enumerate(models):
        (d / "extract" / f"{m.source_id}.json").write_text(dumps(m), encoding="utf-8")
        sources.append(
            SourceRecord(
                source_id=m.source_id,
                original_name=(names or {}).get(m.source_id, f"{m.source_id}.docx"),
                sha256=m.source_sha256,
                size=1,
                copied_at="2026-12-01T10:00:00Z",
                role="base" if k == 0 else "other",
            )
        )
    rec = Workspace(workspace="author/pack", pack="pack", sources=sources)
    return SimpleNamespace(dir=d, record=rec, id="author/pack")


def write_docx(path: Path, paragraphs: list[str]) -> Path:
    """A minimal Word document, one run per paragraph (test sources only)."""
    from xml.sax.saxutils import escape

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(t)}</w:t></w:r></w:p>'
        for t in paragraphs
    )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/><Default Extension="xml" '
            'ContentType="application/xml"/><Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>'
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rId1" Type="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>'
        ),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{w}"><w:body>{body}<w:sectPr/></w:body>'
            "</w:document>"
        ),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return Path(path)


def write_docx_parts(path: Path, body_xml: str, header_xml: str | None = None) -> Path:
    """A minimal Word document from raw body XML (``w:`` prefix), with an
    optional default header holding ``header_xml`` (its paragraphs)."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
        'package.relationships+xml"/><Default Extension="xml" '
        'ContentType="application/xml"/><Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.'
        'wordprocessingml.document.main+xml"/>'
    )
    sect = "<w:sectPr/>"
    parts = {}
    if header_xml is not None:
        ct += (
            '<Override PartName="/word/header1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        )
        sect = f'<w:sectPr><w:headerReference w:type="default" r:id="rIdH"/></w:sectPr>'
        parts["word/_rels/document.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships"><Relationship Id="rIdH" Type="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships/header" '
            'Target="header1.xml"/></Relationships>'
        )
        parts["word/header1.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:hdr xmlns:w="{w}" xmlns:r="{r}">{header_xml}</w:hdr>'
        )
    parts["[Content_Types].xml"] = ct + "</Types>"
    parts["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    parts["word/document.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{w}" xmlns:r="{r}"><w:body>{body_xml}{sect}'
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return Path(path)


def para_xml(text: str) -> str:
    from xml.sax.saxutils import escape

    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'
