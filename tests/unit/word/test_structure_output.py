"""ENG-17 / ENG-4: post-render structural checks (word.structure.check_output).

Each report 13 §3 probe output is caught by the code that names its defect;
clean renders in the corpus produce no finding."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coquill_engine.word.structure import check_output, count_sections

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
SC = CORPUS / "word_engineering" / "structural_corruption"
LA = CORPUS / "word_engineering" / "tag_lookalikes"
NC = CORPUS / "word_engineering" / "notes_and_comments"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def codes(findings):
    return sorted({f.code for f in findings})


def make_docx(path: Path, body: str, extra: dict[str, str] | None = None) -> Path:
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
        'xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<w:body>%s<w:sectPr/></w:body></w:document>" % (W, body)
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
            'package/2006/content-types"><Default Extension="xml" '
            'ContentType="application/xml"/><Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>',
        )
        z.writestr("word/document.xml", doc)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def para(text: str, attrs: str = "") -> str:
    return '<w:p%s><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (attrs, text)


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "name, code, kinds",
    [
        ("p5a_out.docx", "OUT003", None),
        ("p5a2_out.docx", "OUT003", None),
        ("p5d_out.docx", "OUT004", None),
        ("p8_out.docx", "OUT005", {"bookmark", "bookmark name", "w14:paraId"}),
        ("p9_out.docx", "OUT006", {"bookmark", "comment"}),
    ],
)
def test_report13_probe_outputs_are_caught(name, code, kinds):
    findings = check_output(SC / name)
    assert codes(findings) == [code]
    if kinds:
        assert {f.data["kind"] for f in findings if f.code == code} == kinds


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize("name", ["p5b_out_False.docx", "p5c_out_False.docx"])
def test_lost_section_break_is_caught(name):
    # The renderer passes the template's count; the false branch drops one.
    template = SC / (name.split("_out")[0] + "_src.docx")
    assert count_sections(template) == 2
    findings = check_output(SC / name, expected_sections=count_sections(template))
    assert codes(findings) == ["OUT007"]
    assert findings[0].data == {"found": 1, "expected": 2}


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "name",
    [
        "p5b_out_True.docx",
        "p5c_out_True.docx",
    ],
)
def test_true_branches_with_both_sections_are_clean(name):
    template = SC / (name.split("_out")[0] + "_src.docx")
    assert check_output(SC / name, expected_sections=count_sections(template)) == []


@pytest.mark.req("ENG-17", "ENG-4")
@pytest.mark.parametrize(
    "path",
    [
        "spike2/roundtrip/render_p1.docx",
        "spike2/roundtrip/render_p2.docx",
        "spike2/edge_b/p_if_around_table/render_false.docx",
        "spike2/edge_b/tr_if_value_rows/render_false.docx",
        "spike2/edge_c/render_common.docx",
        "spike2/edge_d/d1_render.docx",
        "spike2/edge_d/d3_render.docx",
        "word_engineering/code_execution/p2b_out.docx",
        "word_engineering/control_characters/p3b_out.docx",
        "word_engineering/metadata/p7_out.docx",
    ],
)
def test_clean_renders_have_no_finding(path):
    assert check_output(CORPUS / path) == []


@pytest.mark.req("ENG-17")
def test_spike2_rowless_table_render_is_caught():
    path = CORPUS / "spike2/edge_b/tr_if_all_rows/render_false.docx"
    assert codes(check_output(path)) == ["OUT004"]


@pytest.mark.req("ENG-4", "ENG-15")
def test_leftover_tags_in_endnotes_and_comments():
    # p6: docxtpl fills neither endnotes nor comments; the tags stay literal.
    findings = check_output(NC / "p6_out.docx")
    assert codes(findings) == ["OUT001"]
    parts = {f.location.part for f in findings}
    assert parts == {"word/endnotes.xml", "word/comments.xml"}


@pytest.mark.req("ENG-4", "ENG-17")
def test_fullwidth_brace_leftover_is_caught():
    findings = check_output(LA / "p4_fullwidth_brace.docx")
    assert codes(findings) == ["OUT001"]
    assert "｛｛" in findings[0].data["text"]


@pytest.mark.req("ENG-4")
def test_ascii_leftover_tag(tmp_path):
    p = make_docx(tmp_path / "a.docx", para("Dear {{ name }},"))
    findings = check_output(p)
    assert codes(findings) == ["OUT001"]
    assert findings[0].data["text"] == "{{ name }}"
    assert findings[0].location.paragraph == 0


@pytest.mark.req("ENG-4")
def test_blank_residue(tmp_path):
    body = (
        para("Intro")
        + '<w:p><w:r><w:t xml:space="preserve"></w:t></w:r></w:p>'
        + '<w:p><w:r><w:t xml:space="preserve"></w:t></w:r></w:p>'
        + "<w:p/>"  # an ordinary blank paragraph is not residue
        + para("End")
    )
    findings = check_output(make_docx(tmp_path / "b.docx", body))
    assert codes(findings) == ["OUT002"]
    assert findings[0].data["count"] == 2


@pytest.mark.req("ENG-4")
def test_scaffolding_residue(tmp_path):
    body = para("Payment within [insert number] days.") + para("Signed: ____________")
    findings = check_output(make_docx(tmp_path / "c.docx", body))
    assert codes(findings) == ["OUT008"]
    assert findings[0].data["text"] == "[insert number]"


@pytest.mark.req("ENG-17")
def test_duplicate_revision_and_footnote_reference_ids(tmp_path):
    ins = (
        '<w:p><w:ins w:id="3" w:author="A"><w:r><w:t>x</w:t></w:r></w:ins>'
        '<w:ins w:id="3" w:author="A"><w:r><w:t>y</w:t></w:r></w:ins>'
        '<w:r><w:footnoteReference w:id="2"/></w:r>'
        '<w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
    )
    findings = check_output(make_docx(tmp_path / "d.docx", ins))
    kinds = {f.data["kind"] for f in findings if f.code == "OUT005"}
    assert kinds == {"revision", "footnote reference"}


@pytest.mark.req("ENG-17")
def test_textbox_copies_disagree(tmp_path):
    def box(text):
        return "<w:txbxContent>%s</w:txbxContent>" % para(text)

    body = (
        "<w:p><w:r><mc:AlternateContent>"
        '<mc:Choice Requires="wps"><w:drawing><wps:txbx>%s</wps:txbx></w:drawing></mc:Choice>'
        "<mc:Fallback><w:pict><v:textbox>%s</v:textbox></w:pict></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )
    same = make_docx(tmp_path / "same.docx", body % (box("Acme"), box("Acme")))
    assert check_output(same) == []
    differ = make_docx(tmp_path / "diff.docx", body % (box("Acme"), box("{{ x }}")))
    assert "OUT009" in codes(check_output(differ))


@pytest.mark.req("ENG-17")
def test_cell_ending_in_table_is_caught(tmp_path):
    inner = "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % para("in")
    body = "<w:tbl><w:tr><w:tc>%s%s</w:tc></w:tr></w:tbl>" % (para("x"), inner)
    findings = check_output(make_docx(tmp_path / "e.docx", body))
    assert codes(findings) == ["OUT003"]


CE = CORPUS / "word_engineering" / "code_execution"
ANSWER = "Acme {{ 7*7 }} Ltd"


@pytest.mark.req("ENG-3", "ENG-4")
@pytest.mark.parametrize("name", ["p1_out_1.docx", "p11_out.docx"])
def test_literal_answer_with_tag_syntax_is_not_a_leftover(name):
    # Without the answer the literal reads as a leftover tag ...
    assert codes(check_output(CE / name)) == ["OUT001"]
    # ... with it, the render is correct (ENG-3: rendered literally).
    assert check_output(CE / name, literal_values=[ANSWER]) == []


@pytest.mark.req("ENG-3", "ENG-4")
def test_literal_answer_beside_a_real_leftover(tmp_path):
    # The answer is split across runs; matching is on visible text.
    body = (
        '<w:p><w:r><w:t xml:space="preserve">Party: Acme {{ 7</w:t></w:r>'
        '<w:r><w:t xml:space="preserve">*7 }} Ltd; seat {{ seat }}</w:t></w:r></w:p>'
    )
    findings = check_output(
        make_docx(tmp_path / "m.docx", body), literal_values=[ANSWER]
    )
    assert codes(findings) == ["OUT001"]
    assert [f.data["text"] for f in findings] == ["{{ seat }}"]


@pytest.mark.req("ENG-3", "ENG-4")
def test_escaped_answer_is_matched_unescaped(tmp_path):
    body = para("Smith &amp; Sons {%  raw %}")
    p = make_docx(tmp_path / "e.docx", body)
    assert codes(check_output(p)) == ["OUT001"]
    assert check_output(p, literal_values=["Smith & Sons {%  raw %}"]) == []
