"""Plain-text rendition (word.text.docx_to_text; PRD §5.7 graders read text).

Must include text inside tracked insertions, headers, footers and footnotes
(python-docx's ``.text`` skips inserted runs)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coquill_engine.word.text import docx_to_text

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
HDR = (
    '<?xml version="1.0"?><w:%s xmlns:w="%s" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml">'
)


def p(text: str) -> str:
    return '<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % text


def build(path: Path, body: str, parts: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "word/document.xml",
            HDR % ("document", W)
            + "<w:body>%s<w:sectPr/></w:body></w:document>" % body,
        )
        for name, (root, inner) in parts.items():
            z.writestr(name, HDR % (root, W) + inner + "</w:%s>" % root)
    return path


@pytest.mark.req("ENG-4", "ENG-15")
def test_full_rendition(tmp_path):
    body = (
        '<w:p><w:r><w:t xml:space="preserve">Kept </w:t></w:r>'
        '<w:ins w:id="1" w:author="A"><w:r><w:t>inserted</w:t></w:r></w:ins>'
        '<w:del w:id="2" w:author="A"><w:r><w:delText>deleted</w:delText></w:r></w:del>'
        "<w:r><w:tab/><w:t>after tab</w:t><w:br/><w:t>next line</w:t></w:r></w:p>"
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>'
        ' PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>7</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        "<w:tbl><w:tr><w:tc>%s%s</w:tc><w:tc>%s</w:tc></w:tr></w:tbl>"
        % (p("Name"), p("Title"), p("Acme"))
        + '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        "<wps:txbx><w:txbxContent>%s</w:txbxContent></wps:txbx></w:drawing>"
        "</mc:Choice><mc:Fallback><w:pict><v:textbox><w:txbxContent>%s"
        "</w:txbxContent></v:textbox></w:pict></mc:Fallback></mc:AlternateContent>"
        "</w:r></w:p>" % (p("Box text"), p("Box text"))
    )
    notes = (
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r>'
        "</w:p></w:footnote>"
        '<w:footnote w:id="1">%s</w:footnote>' % p("A footnote.")
    )
    path = build(
        tmp_path / "t.docx",
        body,
        {
            "word/header2.xml": ("hdr", p("Header two")),
            "word/header10.xml": ("hdr", p("Header ten")),
            "word/footer1.xml": ("ftr", p("Footer one")),
            "word/footnotes.xml": ("footnotes", notes),
        },
    )
    assert docx_to_text(path) == (
        "Kept inserted\tafter tab\nnext line\n"
        "7\n"
        "Name Title\tAcme\n"
        "\n"
        "Box text\n"
        "--- header2 ---\nHeader two\n"
        "--- header10 ---\nHeader ten\n"
        "--- footer1 ---\nFooter one\n"
        "--- footnotes ---\n[1] A footnote.\n"
    )


@pytest.mark.req("ENG-4")
def test_rendition_is_deterministic_and_reads_redline_insertions():
    path = CORPUS / "spike2/redline/template_redline.docx"
    first = docx_to_text(path)
    assert first == docx_to_text(path)
    # The tags are inserted as tracked changes in the redline; .text would miss them.
    assert "{{ purpose }}" in first


@pytest.mark.req("ENG-4", "ENG-15")
def test_header_footer_probe():
    text = docx_to_text(
        CORPUS / "probes/dprobes/d5_header_footer/d5_header_footer.docx"
    )
    assert "--- header" in text and "--- footer" in text
    assert "{{ client_name }}" in text


@pytest.mark.req("ENG-15")
def test_footnotes_and_endnotes_appear():
    text = docx_to_text(CORPUS / "word_engineering/code_execution/p1_out_2.docx")
    assert "--- footnotes ---" in text
    text = docx_to_text(CORPUS / "word_engineering/notes_and_comments/p6_out.docx")
    assert text == "Body Acme\n--- endnotes ---\n[1] Endnote {{ party }}\n"
