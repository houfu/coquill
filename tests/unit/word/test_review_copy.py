"""GEN-13 review copy: filled values (between U+E000 and U+E001) highlighted
in a copy; the real output is byte-for-byte unaffected."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coquill_engine.word.review import highlight_marked
from coquill_engine.word.structure import check_output
from coquill_engine.word.text import docx_to_text

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
O, C = "", ""


def build(path: Path, body: str, title: str = "Plain") -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="%s" '
                'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
                'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
                'mc:Ignorable="w14"><w:body>%s<w:sectPr/></w:body></w:document>'
                % (W, body)
            ).encode("utf-8"),
        )
        z.writestr(
            "word/footer1.xml",
            (
                '<?xml version="1.0"?><w:ftr xmlns:w="%s"><w:p><w:r><w:t>Ref %s'
                "M-1%s</w:t></w:r></w:p></w:ftr>" % (W, O, C)
            ).encode("utf-8"),
        )
        z.writestr(
            "docProps/core.xml",
            (
                '<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.'
                'openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc='
                '"http://purl.org/dc/elements/1.1/"><dc:title>%s</dc:title>'
                "</cp:coreProperties>" % title
            ).encode("utf-8"),
        )
    return path


BODY = (
    '<w:p><w:r><w:rPr><w:b/><w:sz w:val="22"/><w:u w:val="single"/></w:rPr>'
    '<w:t xml:space="preserve">The Client is %sAcme Pte Ltd%s, of </w:t></w:r>'
    '<w:r><w:t xml:space="preserve">%s1 Main St</w:t><w:br/><w:t>Singapore</w:t></w:r>'
    "<w:r><w:t>%s.</w:t></w:r></w:p>" % (O, C, O, C)
)


def plain(path: Path) -> str:
    return docx_to_text(path)


@pytest.mark.req("GEN-13")
def test_values_highlighted_and_sentinels_gone(tmp_path):
    marked = build(tmp_path / "marked.docx", BODY, title="%sNDA%s" % (O, C))
    before = marked.read_bytes()
    out = tmp_path / "review.docx"
    assert highlight_marked(marked, out) == 3
    # The input is only read.
    assert marked.read_bytes() == before
    with zipfile.ZipFile(out) as z:
        blobs = {n: z.read(n) for n in z.namelist()}
    for name, data in blobs.items():
        assert O.encode() not in data and C.encode() not in data, name
    from lxml import etree

    root = etree.fromstring(blobs["word/document.xml"])
    ns = {"w": W}
    runs = root.findall(".//w:r", ns)
    lit = [
        "".join(r.xpath(".//w:t/text()", namespaces=ns))
        for r in runs
        if r.find("w:rPr/w:highlight", ns) is not None
    ]
    assert lit == ["Acme Pte Ltd", "1 Main StSingapore"]
    # highlight sits in schema order: after sz, before u; bold kept.
    first = [r for r in runs if r.find("w:rPr/w:highlight", ns) is not None][0]
    order = [c.tag.rsplit("}", 1)[-1] for c in first.find("w:rPr", ns)]
    assert order == ["b", "sz", "highlight", "u"]
    assert first.find("w:rPr/w:highlight", ns).get("{%s}val" % W) == "yellow"
    assert b'mc:Ignorable="w14"' in blobs["word/document.xml"]
    assert b"<dc:title>NDA</dc:title>" in blobs["docProps/core.xml"]
    assert b"<w:highlight" in blobs["word/footer1.xml"]
    # Same visible text as the unmarked output; no structural damage.
    unmarked = build(
        tmp_path / "real.docx", BODY.replace(O, "").replace(C, ""), title="NDA"
    )
    assert plain(out) == plain(unmarked).replace(O, "").replace(C, "")
    assert check_output(out) == []


@pytest.mark.req("GEN-13")
def test_real_output_is_unaffected(tmp_path):
    real = build(tmp_path / "real.docx", BODY.replace(O, "").replace(C, ""))
    before = real.read_bytes()
    out = tmp_path / "copy.docx"
    assert highlight_marked(real, out) == 1  # only the footer carries marks here
    assert real.read_bytes() == before
