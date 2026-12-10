"""ENG-17 lint side, ENG-15, ENG-18: compile-time structure lint
(word.structure.lint_structure) over ParagraphFacts.

The TemplateSource here is built with ``structure.paragraph_facts`` (stdlib),
not with C1's docxtpl reader, so these tests prove the lint against facts of
the §4.2 shape; the tree argument is unused by design (ranges come from the
block tags in raw_text)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import ParagraphFacts, PartSource, TemplateSource
from coquill_engine.word.parts import story_of
from coquill_engine.word.structure import lint_structure as lint_all
from coquill_engine.word.structure import paragraph_facts


def lint_structure(source, tree):
    """Findings without the DOC021 metadata notes (the probe files carry
    app.xml metadata; DOC021 has tests of its own)."""
    return [f for f in lint_all(source, tree) if f.code != "DOC021"]


CORPUS = Path(__file__).resolve().parents[2] / "corpus"
WE = CORPUS / "word_engineering"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = (
    'xmlns:w="%s" xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
    '2006/relationships" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
    % W
)
LINT_STORIES = {
    Story.BODY,
    Story.HEADER,
    Story.FOOTER,
    Story.FOOTNOTES,
    Story.ENDNOTES,
    Story.COMMENTS,
}


def source_of(path: Path, **kw) -> TemplateSource:
    parts = []
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        for n in sorted(names):
            story = story_of(n)
            if not n.endswith(".xml") or story not in LINT_STORIES:
                continue
            parts.append(
                PartSource(
                    part=n,
                    story=story,
                    text="",
                    rendered=story not in (Story.ENDNOTES, Story.COMMENTS),
                    paragraphs=paragraph_facts(z.read(n), n),
                )
            )
        kw.setdefault("comments", "word/comments.xml" in names)
    return TemplateSource(path=str(path), sha256="0" * 64, parts=parts, **kw)


def body_source(body: str) -> TemplateSource:
    xml = (
        '<?xml version="1.0"?><w:document %s><w:body>%s<w:sectPr/></w:body>'
        "</w:document>" % (NS, body)
    ).encode()
    part = PartSource(
        "word/document.xml",
        Story.BODY,
        "",
        paragraphs=paragraph_facts(xml, "word/document.xml"),
    )
    return TemplateSource(path="t.docx", sha256="0" * 64, parts=[part])


def p(text: str, ppr: str = "", inner: str = "") -> str:
    return '<w:p>%s%s<w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (
        ppr and "<w:pPr>%s</w:pPr>" % ppr,
        inner,
        text,
    )


def codes(findings):
    return sorted(f.code for f in findings)


# --- report 13 probes -------------------------------------------------------


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "rel, expected",
    [
        ("structural_corruption/p5a_src.docx", ["DOC007"]),
        ("structural_corruption/p5a2_src.docx", ["DOC007"]),
        ("structural_corruption/p5d_src.docx", ["DOC008"]),
        ("structural_corruption/p5b_src.docx", ["DOC009"]),
        ("structural_corruption/p5c_src.docx", ["DOC009"]),
        ("structural_corruption/p8_src.docx", ["DOC010"]),
        ("structural_corruption/p9_src.docx", ["DOC003", "DOC006", "DOC006"]),
        ("tag_lookalikes/p4_fullwidth_brace.docx", ["DOC005"]),
        ("tag_lookalikes/p4_emdash.docx", ["DOC005"]),
        ("tag_lookalikes/p4_endash_ws.docx", ["DOC005"]),
    ],
)
def test_report13_probe_templates_are_caught(rel, expected):
    assert codes(lint_structure(source_of(WE / rel), [])) == expected


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "rel",
    [
        # Still parse as tags (docxtpl normalises them), or are outside a tag.
        "tag_lookalikes/p4_nbsp.docx",
        "tag_lookalikes/p4_nbsp_in_block.docx",
        "tag_lookalikes/p4_smart_in_filter.docx",
        "tag_lookalikes/p4_ellipsis.docx",
        # Sound templates.
        "code_execution/p2b_src.docx",
        "control_characters/p3c_src.docx",
    ],
)
def test_sound_templates_have_no_finding(rel):
    assert lint_structure(source_of(WE / rel), []) == []


@pytest.mark.req("ENG-17")
def test_p9_anchor_kinds():
    findings = lint_structure(source_of(WE / "structural_corruption/p9_src.docx"), [])
    assert {f.data["kind"] for f in findings if f.code == "DOC006"} == {
        "bookmark",
        "comment",
    }


@pytest.mark.req("ENG-17")
def test_p8_names_the_bookmark():
    (f,) = lint_structure(source_of(WE / "structural_corruption/p8_src.docx"), [])
    assert f.subject == "_Ref123456"
    assert f.location.paragraph == 1


@pytest.mark.req("ENG-15")
def test_tags_in_endnotes_and_comments_are_errors():
    findings = lint_structure(source_of(WE / "notes_and_comments/p6_src.docx"), [])
    assert codes(findings) == ["DOC001", "DOC002", "DOC003"]
    by_code = {f.code: f for f in findings}
    assert by_code["DOC001"].location.story is Story.ENDNOTES
    assert by_code["DOC002"].location.story is Story.COMMENTS


@pytest.mark.req("ENG-15")
def test_endnote_variable_probe_p11b():
    findings = lint_structure(source_of(WE / "code_execution/p11b_src.docx"), [])
    assert codes(findings) == ["DOC001"]


# --- paragraph facts ----------------------------------------------------------


@pytest.mark.req("ENG-17")
def test_paragraph_facts_shape():
    with zipfile.ZipFile(WE / "structural_corruption/p9_src.docx") as z:
        (f,) = paragraph_facts(z.read("word/document.xml"))
    assert f.raw_text == "{{ party }} shall pay"
    starts = [a for a in f.anchors if not a.get("end") and a.get("role") != "end"]
    assert {a["kind"]: a["pos"] for a in starts} == {"comment": 6, "bookmark": 6}
    ends = {a["kind"]: a["pos"] for a in f.anchors if a not in starts}
    assert ends == {"comment": 21, "bookmark": 21}
    with zipfile.ZipFile(WE / "structural_corruption/p5a_src.docx") as z:
        facts = paragraph_facts(z.read("word/document.xml"))
    assert [x.cell for x in facts[:3]] == ["tbl0/tr0/tc0"] * 3
    assert facts[0].cell_paragraphs == 3 and facts[0].row_count == 1
    assert facts[3].cell is None


# --- synthetic constructs -------------------------------------------------------


def fld(instr: str, result: str) -> str:
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> %s </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t xml:space="preserve">%s</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>' % (instr, result)
    )


@pytest.mark.req("ENG-17")
def test_ref_into_optional_text_and_update_note():
    body = p(
        "{%p if x %}"
    ) + '<w:p><w:bookmarkStart w:id="1" w:name="_Ref9"/><w:r><w:t>Clause</w:t>' '</w:r><w:bookmarkEnd w:id="1"/></w:p>' + p(
        "{%p endif %}"
    ) + '<w:p><w:r><w:t xml:space="preserve">See </w:t></w:r>%s</w:p>' % fld(
        "REF _Ref9 \\h", "2"
    )
    findings = lint_structure(body_source(body), [])
    assert codes(findings) == ["DOC011", "DOC019"]
    assert findings[0].data["target"] == "_Ref9"


@pytest.mark.req("ENG-17")
def test_tag_in_field_result_and_date_field():
    body = "<w:p>%s</w:p>" % fld(
        "MERGEFIELD name", "{{ name }}"
    ) + "<w:p>%s</w:p>" % fld('DATE \\@ "d MMMM yyyy"', "1 May")
    assert codes(lint_structure(body_source(body), [])) == ["DOC013", "DOC018"]


@pytest.mark.req("ENG-17")
def test_textbox_data_bound_hidden():
    box = (
        "<w:p><w:r><w:pict><w:txbxContent>%s</w:txbxContent></w:pict></w:r></w:p>"
        % p("{{ boxed }}")
    )
    bound = (
        '<w:sdt><w:sdtPr><w:dataBinding w:xpath="/a" w:storeItemID="{X}"/>'
        "</w:sdtPr><w:sdtContent>%s</w:sdtContent></w:sdt>" % p("{{ bound }}")
    )
    hidden = (
        '<w:p><w:r><w:t xml:space="preserve">Shown </w:t></w:r><w:r><w:rPr>'
        "<w:vanish/></w:rPr><w:t>secret note</w:t></w:r></w:p>"
    )
    findings = lint_structure(body_source(box + bound + hidden), [])
    assert codes(findings) == ["DOC014", "DOC015", "DOC017"]
    assert findings[-1].data["text"] == "secret note"


@pytest.mark.req("ENG-17")
def test_typed_reference_with_optional_numbered_clause():
    body = (
        p("{%p if x %}")
        + p(
            "Optional clause",
            ppr='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>',
        )
        + p("{%p endif %}")
        + p("Subject to clause 5.2, the parties agree.")
    )
    findings = lint_structure(body_source(body), [])
    assert codes(findings) == ["DOC012"]
    assert findings[0].data["text"] == "clause 5.2"


@pytest.mark.req("ENG-17")
def test_tr_condition_on_some_rows_is_fine_on_all_rows_is_not():
    def row(text):
        return "<w:tr><w:tc>%s</w:tc></w:tr>" % p(text)

    some = "<w:tbl>%s</w:tbl>" % "".join(
        row(t) for t in ("Heading", "{%tr if x %}", "Row", "{%tr endif %}")
    )
    assert lint_structure(body_source(some), []) == []
    every = "<w:tbl>%s</w:tbl>" % "".join(
        row(t) for t in ("{%tr for i in xs %}", "{{ i.a }}", "{%tr endfor %}")
    )
    assert codes(lint_structure(body_source(every), [])) == ["DOC008"]


@pytest.mark.req("ENG-17")
def test_p_condition_leaving_a_paragraph_in_the_cell_is_fine():
    cell = "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % (
        p("{%p if y %}") + p("Optional") + p("{%p endif %}") + p("Always")
    )
    assert lint_structure(body_source(cell), []) == []


@pytest.mark.req("ENG-17")
def test_lookalike_variants():
    body = p("{ { a }}") + p("{{ b }") + p("{% if c")
    findings = lint_structure(body_source(body), [])
    assert codes(findings) == ["DOC005", "DOC005", "DOC005"]


@pytest.mark.req("ENG-15", "ENG-18")
def test_package_level_facts_and_docprops():
    props = PartSource(
        "docProps/core.xml",
        Story.DOCPROPS,
        "",
        paragraphs=[
            ParagraphFacts(0, "core:title", "{{ title }}"),
            ParagraphFacts(1, "core:author", "Jane Partner"),
            ParagraphFacts(2, "core:keywords", "{{ kw }}"),
        ],
    )
    src = TemplateSource(
        path="t.docx",
        sha256="0" * 64,
        parts=[props],
        tracked_changes=["ins", "rPrChange"],
        comments=True,
        external_template="https://evil.example/t.dotm",
    )
    findings = lint_all(src, [])
    assert codes(findings) == ["DOC003", "DOC004", "DOC016", "DOC020", "DOC021"]
    by = {f.code: f for f in findings}
    assert by["DOC004"].data["kinds"] == "ins, rPrChange"
    assert by["DOC021"].data == {"item": "core:author", "value": "Jane Partner"}
    assert "core:keywords" in by["DOC020"].message


@pytest.mark.req("ENG-17", "ENG-15")
@pytest.mark.parametrize(
    "rel, expected",
    [
        ("structural_corruption/p5a_src.docx", ["DOC007"]),
        ("structural_corruption/p5d_src.docx", ["DOC008"]),
        ("structural_corruption/p5b_src.docx", ["DOC009"]),
        ("structural_corruption/p5c_src.docx", ["DOC009"]),
        ("structural_corruption/p8_src.docx", ["DOC010"]),
        ("structural_corruption/p9_src.docx", ["DOC003", "DOC006", "DOC006"]),
        ("tag_lookalikes/p4_fullwidth_brace.docx", ["DOC005"]),
        ("tag_lookalikes/p4_nbsp.docx", []),
        ("notes_and_comments/p6_src.docx", ["DOC001", "DOC002", "DOC003"]),
    ],
)
def test_probes_through_the_docxtpl_reader(rel, expected):
    """The same probes read by C1's ``adapter.read_template``. The probe
    templates carry an author in core.xml, so DOC021 notes are expected too."""
    from coquill_engine.word.adapter import read_template

    findings = lint_structure(read_template(WE / rel), [])
    assert codes(f for f in findings if f.code != "DOC021") == expected
    assert all(f.data["item"] != "core:title" for f in findings if f.code == "DOC021")


@pytest.mark.req("ENG-17")
def test_dash_inside_a_string_literal_is_not_a_lookalike():
    body = (
        p("{% if kind == 'fixed — term' %}Fixed{% endif %}")
        + p("{{ x|default('–') }}")
        + p("{{ y|default(“a – b”) }}")
    )
    assert lint_structure(body_source(body), []) == []
    # A dash outside the quotes still fires.
    assert codes(lint_structure(body_source(p("{{ a—b|default('–') }}")), [])) == [
        "DOC005"
    ]


# --- verifier findings (F1, F6, F10, look-alikes) --------------------------------------


@pytest.mark.req("ENG-1", "ENG-17")
def test_f1_text_beside_a_paragraph_tag_is_doc022():
    body = (
        p("5. Governing law. {%p if show %}")
        + p("inner")
        + p("{%p endif %} The Supplier shall pay {{ fee }}.")
    )
    findings = lint_structure(body_source(body), [])
    assert codes(findings) == ["DOC022", "DOC022"]
    assert {f.data["scope"] for f in findings} == {"paragraph"}
    assert findings[1].data["tag"] == "{%p endif %}"


@pytest.mark.req("ENG-1", "ENG-17")
def test_f1_text_beside_a_row_tag_is_doc022():
    def row(*cells):
        return "<w:tr>%s</w:tr>" % "".join("<w:tc>%s</w:tc>" % p(c) for c in cells)

    table = "<w:tbl>%s</w:tbl>" % (
        row("Heading", "")
        + row("{%tr if show %}", "Fee payable: {{ fee }}")
        + row("Row", "x")
        + row("{%tr endif %}", "")
    )
    findings = [f for f in lint_structure(body_source(table), []) if f.code == "DOC022"]
    assert len(findings) == 1 and findings[0].data["scope"] == "row"
    # a block tag alone in its row is fine (the d3 probe's shape)
    clean = "<w:tbl>%s</w:tbl>" % (
        row("Item", "Amount")
        + row("{%tr for item in items %}", "")
        + row("{{ item.a }}", "{{ item.b }}")
        + row("{%tr endfor %}", "")
    )
    assert lint_structure(body_source(clean), []) == []


@pytest.mark.req("ENG-17")
def test_f1_probes_d2_d3_have_no_doc022():
    probes = CORPUS / "probes" / "dprobes"
    for name in ("d2_p_tags", "d3_tr_tags"):
        findings = lint_structure(source_of(probes / name / (name + ".docx")), [])
        assert "DOC022" not in codes(findings), name


@pytest.mark.req("ENG-17")
def test_f10_loop_block_data_and_message():
    def row(*cells):
        return "<w:tr>%s</w:tr>" % "".join("<w:tc>%s</w:tc>" % p(c) for c in cells)

    every = "<w:tbl>%s</w:tbl>" % (
        row("{%tr for i in xs %}") + row("{{ i.a }}") + row("{%tr endfor %}")
    )
    (f,) = lint_structure(body_source(every), [])
    assert f.code == "DOC008"
    assert f.data["block_kind"] == "for" and f.data["list"] == "xs"
    assert "empty list" in f.message
    cell = "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % (
        p("{%p for m in ms %}") + p("{{ m }}") + p("{%p endfor %}")
    )
    (f,) = lint_structure(body_source(cell), [])
    assert f.code == "DOC007" and f.data["list"] == "ms"
    assert "empty list" in f.message and "false branch" not in f.message
    (f,) = lint_structure(source_of(WE / "structural_corruption/p5a_src.docx"), [])
    assert f.data["block_kind"] == "if" and "list" not in f.data


@pytest.mark.req("ENG-17")
def test_f6a_tc_block_over_every_cell_of_a_row():
    row = "<w:tbl><w:tr>%s</w:tr></w:tbl>" % "".join(
        "<w:tc>%s</w:tc>" % p(c)
        for c in ("{%tc for i in xs %}", "{{ i }}", "{%tc endfor %}")
    )
    findings = [f for f in lint_structure(body_source(row), []) if f.code == "DOC008"]
    assert len(findings) == 1 and findings[0].data["scope"] == "row"
    assert "no cell" in findings[0].message


def _header_source(paras: str, story=Story.HEADER, part="word/header1.xml"):
    root = {"header1": "hdr", "footer1": "ftr"}.get(part.split("/")[-1][:-4], "hdr")
    xml = ('<?xml version="1.0"?><w:%s %s>%s</w:%s>' % (root, NS, paras, root)).encode()
    ps = PartSource(part, story, "", paragraphs=paragraph_facts(xml, part))
    return TemplateSource(path="nowhere.docx", sha256="0" * 64, parts=[ps])


@pytest.mark.req("ENG-17")
def test_f6b_condition_can_empty_a_header_or_footnote(tmp_path):
    whole = p("{%p if show %}") + p("Confidential") + p("{%p endif %}")
    (f,) = lint_structure(_header_source(whole), [])
    assert f.code == "DOC023" and f.data["story"] == "header"
    kept = p("Page") + whole
    assert lint_structure(_header_source(kept), []) == []
    # footnotes are judged per note, from the package
    notes = (
        '<w:footnote w:type="separator" w:id="-1"><w:p/></w:footnote>'
        '<w:footnote w:id="1">%s</w:footnote><w:footnote w:id="2">%s</w:footnote>'
        % (p("Kept note"), whole)
    )
    xml = (
        '<?xml version="1.0"?><w:footnotes %s>%s</w:footnotes>' % (NS, notes)
    ).encode()
    path = tmp_path / "fn.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/footnotes.xml", xml)
    part = PartSource(
        "word/footnotes.xml",
        Story.FOOTNOTES,
        "",
        paragraphs=paragraph_facts(xml, "word/footnotes.xml"),
    )
    src = TemplateSource(path=str(path), sha256="0" * 64, parts=[part])
    (f,) = lint_structure(src, [])
    assert f.code == "DOC023" and f.data["story"] == "footnote"
    assert f.location.paragraph == 2


@pytest.mark.req("ENG-17")
def test_f6c_range_split_by_a_condition_is_doc024():
    body = (
        '<w:p><w:bookmarkStart w:id="3" w:name="Clause"/><w:r><w:t xml:space="preserve">'
        'Pay {% if x %}now</w:t></w:r><w:bookmarkEnd w:id="3"/><w:r><w:t>'
        "{% endif %}</w:t></w:r></w:p>"
    )
    (f,) = lint_structure(body_source(body), [])
    assert f.code == "DOC024" and f.data["name"] == "Clause"
    both_outside = (
        '<w:p><w:bookmarkStart w:id="3" w:name="Clause"/><w:r><w:t>Pay {% if x %}now'
        '{% endif %}</w:t></w:r><w:bookmarkEnd w:id="3"/></w:p>'
    )
    assert lint_structure(body_source(both_outside), []) == []


@pytest.mark.req("ENG-17")
def test_f6c_d4_template_fails_at_compile():
    src = source_of(CORPUS / "spike2" / "edge_d" / "d4_template.docx")
    findings = [f for f in lint_structure(src, []) if f.code == "DOC024"]
    assert len(findings) == 1 and "no start" in findings[0].message


@pytest.mark.req("ENG-17")
def test_f6c_d4_template_through_the_docxtpl_reader():
    from coquill_engine.word.adapter import read_template

    src = read_template(CORPUS / "spike2" / "edge_d" / "d4_template.docx")
    assert "DOC024" in codes(lint_structure(src, []))


@pytest.mark.req("ENG-17")
def test_lookalikes_fullwidth_percent_and_zero_width():
    body = p("{％ if x ％}") + p("{​{ name }}") + p("{{ na​me }}")
    findings = lint_structure(body_source(body), [])
    assert codes(findings) == ["DOC005", "DOC005", "DOC005"]
    assert {f.location.paragraph for f in findings} == {0, 1, 2}


# --- second verifier round (N2, N3d, N3e, F1 leftover, F7, metadata) -----------------


def _cell_table(*cells):
    return "<w:tbl><w:tr>%s</w:tr></w:tbl>" % "".join(
        "<w:tc>%s</w:tc>" % c for c in cells
    )


@pytest.mark.req("ENG-17")
def test_n2_inline_block_closing_at_another_depth_is_doc025():
    body = _cell_table(p("A {% if show %}")) + p("{% endif %} after") + p("LATER TEXT")
    (f,) = lint_structure(body_source(body), [])
    assert f.code == "DOC025"
    assert f.data["open"] == "{% if show %}"
    assert f.data["open_scope"].startswith("table cell")
    assert f.data["close_scope"] == "the body level"


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "wrap",
    [
        "<w:p><w:r><w:pict><w:txbxContent>%s</w:txbxContent></w:pict></w:r></w:p>",
        "<w:sdt><w:sdtPr/><w:sdtContent>%s</w:sdtContent></w:sdt>",
    ],
    ids=["text box", "content control"],
)
def test_n2_from_a_text_box_or_content_control(wrap):
    body = wrap % p("A {% if show %}") + p("{% endif %} after")
    assert "DOC025" in codes(lint_structure(body_source(body), []))


@pytest.mark.req("ENG-17")
def test_n2_pair_split_across_two_cells_and_sound_shapes():
    split = _cell_table(p("{% if show %}A"), p("B{% endif %}"))
    assert codes(lint_structure(body_source(split), [])) == ["DOC025"]
    # Same level across paragraphs (v3 style) and a {%tr%} pair across rows: fine.
    same = p("{% if x %}") + p("Clause") + p("{% endif %}")
    assert lint_structure(body_source(same), []) == []
    rows = "<w:tbl>%s</w:tbl>" % "".join(
        "<w:tr><w:tc>%s</w:tc></w:tr>" % p(t)
        for t in ("Head", "{%tr if x %}", "Row", "{%tr endif %}")
    )
    assert lint_structure(body_source(rows), []) == []


@pytest.mark.req("ENG-17")
def test_n3d_two_optional_row_blocks_that_cover_every_row():
    def row(t):
        return "<w:tr><w:tc>%s</w:tc></w:tr>" % p(t)

    table = "<w:tbl>%s</w:tbl>" % "".join(
        row(t)
        for t in (
            "{%tr for a in xs %}",
            "{{ a }}",
            "{%tr endfor %}",
            "{%tr for b in ys %}",
            "{{ b }}",
            "{%tr endfor %}",
        )
    )
    (f,) = lint_structure(body_source(table), [])
    assert f.code == "DOC008" and f.data["scope"] == "table"
    assert [b["list"] for b in f.data["blocks"]] == ["xs", "ys"]
    with_head = table.replace("<w:tbl>", "<w:tbl>" + row("Heading"), 1)
    assert lint_structure(body_source(with_head), []) == []


@pytest.mark.req("ENG-17")
def test_n3e_text_in_a_nested_table_counts_for_the_row():
    nested = "<w:tbl><w:tr><w:tc>%s</w:tc></w:tr></w:tbl>" % p("Fee: {{ fee }}")
    table = "<w:tbl>%s</w:tbl>" % (
        "<w:tr><w:tc>%s</w:tc><w:tc>%s%s</w:tc></w:tr>"
        % (p("{%tr if show %}"), nested, p(""))
        + "<w:tr><w:tc>%s</w:tc></w:tr>" % p("Row")
        + "<w:tr><w:tc>%s</w:tc></w:tr>" % p("{%tr endif %}")
    )
    found = [f for f in lint_structure(body_source(table), []) if f.code == "DOC022"]
    assert len(found) == 1 and found[0].data["scope"] == "row"


def _docx_with_body(tmp_path, body: str) -> TemplateSource:
    xml = (
        '<?xml version="1.0"?><w:document %s><w:body>%s<w:sectPr/></w:body>'
        "</w:document>" % (NS, body)
    )
    path = tmp_path / "t.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    return source_of(path)


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "inner, what",
    [
        ("<w:r><w:drawing/></w:r>", "a picture"),
        ('<w:r><w:footnoteReference w:id="1"/></w:r>', "a footnote reference"),
        ('<w:fldSimple w:instr=" PAGE "/>', "a field"),
    ],
)
def test_f1_non_text_content_beside_a_block_tag(tmp_path, inner, what):
    body = (
        "<w:p><w:r><w:t>{%p if show %}</w:t></w:r>"
        + inner
        + "</w:p>"
        + p("inner")
        + p("{%p endif %}")
    )
    (f,) = lint_structure(_docx_with_body(tmp_path, body), [])
    assert f.code == "DOC022" and f.data["content"] == what


@pytest.mark.req("ENG-15")
def test_f7_tag_in_another_part_is_doc020():
    other = PartSource(
        "word/numbering.xml",
        Story.OTHER,
        "",
        rendered=False,
        paragraphs=[ParagraphFacts(0, "word/numbering.xml#lvlText", "{{ n }}.")],
    )
    src = TemplateSource(path="t.docx", sha256="0" * 64, parts=[other])
    (f,) = lint_structure(src, [])
    assert f.code == "DOC020" and f.location.part == "word/numbering.xml"
    assert "word/numbering.xml (word/numbering.xml#lvlText)" in f.message


@pytest.mark.req("ENG-18")
def test_lint_reports_custom_and_app_metadata_as_doc021():
    findings = [
        f
        for f in lint_all(source_of(WE / "metadata/p7_src.docx"), [])
        if f.code == "DOC021"
    ]
    items = {f.data["item"]: f.data["value"] for f in findings}
    assert items["custom:ClientMatter"] == "HEL-0042"
    assert items["custom:DocID"] == "ACTIVE/123456.1"
    assert items["app:Company"] == "Helios Grid Pte Ltd"


# --- third round: DOC008 over several row blocks; DOC025 per note ---------------------


def _rows_table(*texts):
    return "<w:tbl>%s</w:tbl>" % "".join(
        "<w:tr><w:tc>%s</w:tc></w:tr>" % p(t) for t in texts
    )


OPT_HEADER = ("{%tr if show %}", "Header", "{%tr endif %}")
LOOP_XS = ("{%tr for i in xs %}", "{{ i.n }}", "{%tr endfor %}")
LOOP_YS = ("{%tr for j in ys %}", "{{ j.n }}", "{%tr endfor %}")


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "rows, mins",
    [
        (OPT_HEADER + LOOP_XS, {"xs": 1}),  # optional header + required loop
        (LOOP_XS + LOOP_YS, {"xs": 1, "ys": 0}),  # one of two loops required
        (LOOP_XS, {"xs": 1}),  # a single required loop
    ],
    ids=["optional header + required loop", "one loop required", "required loop"],
)
def test_doc008_accepts_tables_that_always_keep_a_row(rows, mins):
    src = body_source(_rows_table(*rows))
    assert lint_structure_m(src, mins) == []


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize(
    "rows, mins",
    [
        (LOOP_XS + LOOP_YS, {"xs": 0, "ys": 0}),  # two optional loops
        (OPT_HEADER, {}),  # an if row block alone
        (OPT_HEADER + LOOP_XS, {"xs": 0}),  # optional loop plus an if
    ],
    ids=["two optional loops", "if alone", "optional loop + if"],
)
def test_doc008_refuses_tables_that_can_lose_every_row(rows, mins):
    findings = lint_structure_m(body_source(_rows_table(*rows)), mins)
    assert codes(findings) == ["DOC008"]


def lint_structure_m(src, mins):
    from coquill_engine.word.structure import lint_structure as lint

    return [f for f in lint(src, [], min_items=mins) if f.code != "DOC021"]


@pytest.mark.req("ENG-17")
def test_doc008_data_lets_the_compiler_decide_without_min_items():
    (f,) = lint_structure(body_source(_rows_table(*(OPT_HEADER + LOOP_XS))), [])
    assert f.data["blocks"] == [
        {"block_kind": "if", "block": "tr"},
        {"block_kind": "for", "block": "tr", "list": "xs"},
    ]


def _notes_source(tmp_path, notes: list[str]) -> TemplateSource:
    body = "".join(
        '<w:footnote w:id="%d">%s</w:footnote>' % (i + 1, "".join(p(t) for t in n))
        for i, n in enumerate(notes)
    )
    xml = (
        '<?xml version="1.0"?><w:footnotes %s><w:footnote w:type="separator" '
        'w:id="-1"><w:p/></w:footnote>%s</w:footnotes>' % (NS, body)
    ).encode()
    path = tmp_path / "fn.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/footnotes.xml", xml)
    part = PartSource(
        "word/footnotes.xml",
        Story.FOOTNOTES,
        "",
        paragraphs=paragraph_facts(xml, "word/footnotes.xml"),
    )
    return TemplateSource(path=str(path), sha256="0" * 64, parts=[part])


@pytest.mark.req("ENG-17")
def test_doc025_block_opened_in_one_footnote_closed_in_the_next(tmp_path):
    src = _notes_source(tmp_path, [["one {% if show %}"], ["{% endif %} two"]])
    (f,) = lint_structure(src, [])
    assert f.code == "DOC025"
    assert f.data["open_scope"].startswith("note 0") and f.data[
        "close_scope"
    ].startswith("note 1")


@pytest.mark.req("ENG-17")
def test_doc025_accepts_blocks_wholly_inside_their_footnotes(tmp_path):
    one = _notes_source(tmp_path, [["one {% if show %}", "more", "{% endif %} two"]])
    assert lint_structure(one, []) == []
    two = _notes_source(
        tmp_path, [["a {% if x %}b{% endif %}"], ["{% if y %}", "c", "{% endif %}"]]
    )
    assert lint_structure(two, []) == []
