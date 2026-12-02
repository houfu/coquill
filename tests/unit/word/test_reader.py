"""The template reader (WP-C1): ``word.adapter.read_template`` and
``word.reader_for`` against DESIGN.md §4.2 and ENG-15 (reader side)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from coquill_engine.errors import DependencyMissing, RefusedDocument
from coquill_engine.schema.common import Story
from coquill_engine.schema.reader import RENDERED_PROPERTIES
from coquill_engine.word import adapter, reader_for

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
DPROBES = sorted((CORPUS / "probes" / "dprobes").glob("*/*.docx"))
WE = CORPUS / "word_engineering"
TEMPLATES = DPROBES + [
    CORPUS / "spike1" / "pack" / "consulting_agreement.docx",
    CORPUS / "spike2" / "template" / "template.docx",
    CORPUS / "issue16" / "issue16_repro.docx",
    CORPUS / "issue16" / "pr19_word_artifacts.docx",
    WE / "code_execution" / "p1_src_2.docx",
    WE / "code_execution" / "p11_src.docx",
    WE / "notes_and_comments" / "p6_src.docx",
]


def _env():
    from jinja2 import StrictUndefined
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    return ImmutableSandboxedEnvironment(autoescape=True, undefined=StrictUndefined)


def rebuild(src: Path, dst: Path, replace: dict[str, bytes | None]) -> Path:
    """Copy a package, replacing (or with None, dropping) members."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            if item.filename in replace:
                data = replace.pop(item.filename)
                if data is not None:
                    zout.writestr(item.filename, data)
            else:
                zout.writestr(item, zin.read(item.filename))
        for name, data in replace.items():
            if data is not None:
                zout.writestr(name, data)
    return dst


DOC_HEAD = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    ' xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
    ' xmlns:v="urn:schemas-microsoft-com:vml"><w:body>'
)
DOC_TAIL = (
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>'
)


def with_body(tmp_path: Path, body: str, name: str = "t.docx") -> Path:
    src = WE / "file_types" / "p10.docx"
    xml = (DOC_HEAD + body + DOC_TAIL).encode()
    return rebuild(src, tmp_path / name, {"word/document.xml": xml})


def nodes(text: str):
    from jinja2 import nodes as n

    return _env().parse(text), n


# ------------------------------------------------------------ line alignment


@pytest.mark.req("ENG-15", "ENG-1")
@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.stem)
def test_every_output_name_sits_on_its_paragraph_line(path):
    """Jinja lineno - 1 is the paragraph index: every variable the compiler
    sees is in the raw text of the paragraph its line names (DESIGN §4.2)."""
    source = adapter.read_template(path)
    checked = 0
    for part in source.parts:
        if part.story is Story.DOCPROPS:
            continue
        ast, n = nodes(part.text)
        assert part.text.count("\n") < max(len(part.paragraphs), 1)
        for node in ast.find_all((n.Name, n.Getattr)):
            name = node.name if isinstance(node, n.Name) else node.attr
            raw = part.paragraphs[node.lineno - 1].raw_text
            assert name in raw, (part.part, node.lineno, name, raw)
            checked += 1
        for node in ast.find_all((n.If, n.For)):
            assert "{%" in part.paragraphs[node.lineno - 1].raw_text
    assert checked > 0


@pytest.mark.req("ENG-15")
def test_p_tags_keep_their_lines_after_patching():
    """d2: docxtpl replaces whole {%p %} paragraphs (7 <w:p> become 3), yet
    the if/for and the variables keep their own paragraph's line."""
    source = adapter.read_template(CORPUS / "probes/dprobes/d2_p_tags/d2_p_tags.docx")
    body = source.parts[0]
    assert [p.index for p in body.paragraphs] == list(range(7))
    ast, n = nodes(body.text)
    assert [x.lineno for x in ast.find_all(n.If)] == [1]
    assert [x.lineno for x in ast.find_all(n.For)] == [4]
    names = {x.name: x.lineno for x in ast.find_all(n.Name)}
    assert names["seat_city"] == 2 and names["signatory_name"] == 7
    assert body.paragraphs[0].raw_text.startswith("{%p if")


@pytest.mark.req("ENG-15")
def test_self_closed_paragraphs_and_tr_rows_count():
    """d3: empty cells hold <w:p/>, which the DOM counts and so must the
    markers; the {%tr for %} row keeps line 1, the total line 7."""
    source = adapter.read_template(CORPUS / "probes/dprobes/d3_tr_tags/d3_tr_tags.docx")
    body = source.parts[0]
    assert len(body.paragraphs) == 7
    ast, n = nodes(body.text)
    assert [x.lineno for x in ast.find_all(n.For)] == [1]
    names = {x.name: x.lineno for x in ast.find_all(n.Name)}
    assert names["total_amount"] == 7
    first = body.paragraphs[0]
    assert first.cell == "tbl0/tr0/tc0" and first.row_count == 3
    assert first.cell_paragraphs == 1
    assert body.paragraphs[6].path == "document/p0" and body.paragraphs[6].cell is None


@pytest.mark.req("ENG-15")
def test_nested_table_paragraphs_are_counted():
    source = adapter.read_template(
        CORPUS / "probes/dprobes/d6_nested_table/d6_nested_table.docx"
    )
    body = source.parts[0]
    hit = [p for p in body.paragraphs if "nested_cell_var" in p.raw_text][0]
    assert hit.cell == "tbl1/tr0/tc0"
    assert hit.path == "document/tbl0/tr0/tc0/tbl1/tr0/tc0/p0"
    ast, n = nodes(body.text)
    names = {x.name: x.lineno for x in ast.find_all(n.Name)}
    assert names["nested_cell_var"] == hit.index + 1


# ------------------------------------------------------------- parts (ENG-15)


@pytest.mark.req("ENG-15", "D8")
def test_a_variable_in_a_footnote_is_asked_for():
    """The footnote is a rendered part whose AST names its variable (v3's
    docx branch fell back to body paragraph text: D8)."""
    source = adapter.read_template(WE / "code_execution" / "p1_src_1.docx")
    foot = [p for p in source.parts if p.story is Story.FOOTNOTES]
    assert len(foot) == 1 and foot[0].rendered and foot[0].part == "word/footnotes.xml"
    ast, n = nodes(foot[0].text)
    assert {x.name for x in ast.find_all(n.Name)} == {"party"}


@pytest.mark.req("ENG-15")
def test_headers_and_footers_are_parts():
    source = adapter.read_template(
        CORPUS / "probes/dprobes/d5_header_footer/d5_header_footer.docx"
    )
    stories = {p.part: p.story for p in source.parts}
    assert stories["word/header1.xml"] is Story.HEADER
    assert stories["word/footer1.xml"] is Story.FOOTER
    for part in source.parts:
        if part.story in (Story.HEADER, Story.FOOTER):
            ast, n = nodes(part.text)
            assert list(ast.find_all(n.Name)), part.part


@pytest.mark.req("ENG-15")
def test_endnotes_and_comments_are_read_but_not_rendered():
    source = adapter.read_template(WE / "notes_and_comments" / "p6_src.docx")
    by_story = {p.story: p for p in source.parts}
    assert by_story[Story.BODY].rendered
    for story in (Story.ENDNOTES, Story.COMMENTS):
        part = by_story[story]
        assert part.rendered is False
        ast, n = nodes(part.text)
        assert {x.name for x in ast.find_all(n.Name)} == {"party"}
    assert source.comments is True
    # rendered parts come first, then those read only for lint
    flags = [p.rendered for p in source.parts]
    assert flags == sorted(flags, reverse=True)


@pytest.mark.req("ENG-15")
def test_core_properties_part(tmp_path):
    """One paragraph per property; the six rendered first; a tag in
    keywords is read (for DOC020) on a later line."""
    src = WE / "code_execution" / "p1_src_1.docx"
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/'
        '2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:dcterms="http://purl.org/dc/terms/">'
        "<cp:keywords>{{ kw }}</cp:keywords><dc:title>NDA {{ party }}</dc:title>"
        "<dc:description>{{ note }}</dc:description><dc:creator>Jane</dc:creator>"
        "</cp:coreProperties>"
    ).encode()
    path = rebuild(src, tmp_path / "core.docx", {"docProps/core.xml": core})
    source = adapter.read_template(path)
    part = [p for p in source.parts if p.story is Story.DOCPROPS][0]
    assert part.part == "docProps/core.xml" and part.rendered
    paths = [p.path for p in part.paragraphs]
    assert paths[:6] == list(RENDERED_PROPERTIES)
    assert paths[6:] == ["core:keywords"]
    ast, n = nodes(part.text)
    lines = {x.name: x.lineno for x in ast.find_all(n.Name)}
    assert part.paragraphs[lines["party"] - 1].path == "core:title"
    assert part.paragraphs[lines["note"] - 1].path == "core:comments"
    assert part.paragraphs[lines["kw"] - 1].path == "core:keywords"


# --------------------------------------------------------- package facts


@pytest.mark.req("ENG-15")
def test_redline_reports_tracked_changes_and_comments():
    source = adapter.read_template(CORPUS / "spike2/redline/template_redline.docx")
    assert source.tracked_changes == ["del", "ins"]
    assert source.comments is True


REVISION_SNIPPETS = {
    "ins": '<w:p><w:ins w:id="1" w:author="a"><w:r><w:t>x</w:t></w:r></w:ins></w:p>',
    "moveFrom": '<w:p><w:moveFrom w:id="1" w:author="a"><w:r><w:delText>x'
    "</w:delText></w:r></w:moveFrom></w:p>",
    "moveTo": '<w:p><w:moveTo w:id="1" w:author="a"><w:r><w:t>x</w:t></w:r>'
    "</w:moveTo></w:p>",
    "rPrChange": '<w:p><w:r><w:rPr><w:b/><w:rPrChange w:id="1" w:author="a">'
    "<w:rPr/></w:rPrChange></w:rPr><w:t>x</w:t></w:r></w:p>",
    "pPrChange": '<w:p><w:pPr><w:jc w:val="center"/><w:pPrChange w:id="1" '
    'w:author="a"><w:pPr/></w:pPrChange></w:pPr><w:r><w:t>x</w:t></w:r></w:p>',
    "tcPrChange": '<w:tbl><w:tr><w:tc><w:tcPr><w:tcPrChange w:id="1" w:author="a">'
    "<w:tcPr/></w:tcPrChange></w:tcPr><w:p/></w:tc></w:tr></w:tbl><w:p/>",
    "cellIns": '<w:tbl><w:tr><w:tc><w:tcPr><w:cellIns w:id="1" w:author="a"/>'
    "</w:tcPr><w:p/></w:tc></w:tr></w:tbl><w:p/>",
    "sectPrChange": '<w:p><w:pPr><w:sectPr><w:sectPrChange w:id="1" w:author="a">'
    "<w:sectPr/></w:sectPrChange></w:sectPr></w:pPr></w:p>",
}


@pytest.mark.req("ENG-15")
@pytest.mark.parametrize("kind", sorted(REVISION_SNIPPETS))
def test_every_kind_of_tracked_change_is_reported(tmp_path, kind):
    path = with_body(tmp_path, REVISION_SNIPPETS[kind])
    source = adapter.read_template(path)
    assert kind in source.tracked_changes
    assert source.comments is False


@pytest.mark.req("ENG-15")
def test_comment_anchor_without_part_counts_as_comments(tmp_path):
    body = (
        '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>x</w:t></w:r>'
        '<w:commentRangeEnd w:id="0"/></w:p>'
    )
    assert adapter.read_template(with_body(tmp_path, body)).comments is True


@pytest.mark.req("ENG-15")
def test_external_attached_template(tmp_path):
    src = WE / "metadata" / "p7_src.docx"
    assert adapter.read_template(src).external_template is None  # rId dangles
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"><Relationship Id="rT" Type="http://schemas.openxmlformats'
        '.org/officeDocument/2006/relationships/attachedTemplate" Target="https://'
        'templates.example.com/ClientX.dotm" TargetMode="External"/></Relationships>'
    ).encode()
    path = rebuild(src, tmp_path / "ext.docx", {"word/_rels/settings.xml.rels": rels})
    assert (
        adapter.read_template(path).external_template
        == "https://templates.example.com/ClientX.dotm"
    )
    local = rels.replace(
        b"https://templates.example.com/ClientX.dotm",
        b"file:///C:/Templates/Normal.dotm",
    )
    path = rebuild(src, tmp_path / "loc.docx", {"word/_rels/settings.xml.rels": local})
    assert adapter.read_template(path).external_template is None


@pytest.mark.req("ENG-15")
def test_source_identity():
    path = WE / "code_execution" / "p1_src_1.docx"
    source = adapter.read_template(path)
    import hashlib

    assert source.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert source.path == str(path) and source.reader == "docxtpl"


# -------------------------------------------------------------- refusals


@pytest.mark.req("ENG-15")
def test_refuses_what_is_not_a_docx(tmp_path):
    cases = {
        "plain.docx": b"hello, not a zip",
        "enc.docx": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64,
    }
    for name, data in cases.items():
        p = tmp_path / name
        p.write_bytes(data)
        with pytest.raises(RefusedDocument):
            adapter.read_template(p)
    z = tmp_path / "other.docx"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("hello.txt", "x")
    with pytest.raises(RefusedDocument):
        adapter.read_template(z)
    with pytest.raises(RefusedDocument) as exc:
        adapter.read_template(WE / "file_types" / "p10.dotx")
    assert exc.value.details["reason"] == "dotx"
    with pytest.raises(RefusedDocument) as exc:
        adapter.read_template(WE / "file_types" / "p10.docm")
    assert exc.value.details["reason"] == "docm"


# ------------------------------------------------------------ ParagraphFacts


FACTS_BODY = (
    # 0: bookmark inside a split tag, REF field, hidden run
    '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="0"/>'
    '<w:numId w:val="3"/></w:numPr></w:pPr>'
    "<w:r><w:t>{{ par</w:t></w:r>"
    '<w:bookmarkStart w:id="7" w:name="_Ref1"/>'
    "<w:r><w:t>ty }} see </w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> REF _Ref1 \\h </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>1.2</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    '<w:bookmarkEnd w:id="7"/>'
    "<w:r><w:rPr><w:vanish/></w:rPr><w:t>secret</w:t></w:r>"
    '<w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
    # 1: a data-bound content control, then a section break
    '<w:sdt><w:sdtPr><w:dataBinding w:xpath="/a" w:storeItemID="{X}"/>'
    "</w:sdtPr><w:sdtContent><w:p><w:r><w:t>{{ bound }}</w:t></w:r></w:p>"
    "</w:sdtContent></w:sdt>"
    "<w:p><w:pPr><w:sectPr/></w:pPr><w:r><w:t>end of section</w:t></w:r></w:p>"
    # 3: a text box stored twice (Choice and Fallback); 4, 5 inside it
    "<w:p><w:r><w:t>Box: </w:t></w:r><w:r><mc:AlternateContent><mc:Choice "
    'Requires="wps"><w:drawing><wps:txbx><w:txbxContent><w:p><w:r><w:t>{{ boxed }}'
    "</w:t></w:r></w:p></w:txbxContent></wps:txbx></w:drawing></mc:Choice>"
    "<mc:Fallback><w:pict><v:textbox><w:txbxContent><w:p><w:r><w:t>{{ boxed }}"
    "</w:t></w:r></w:p></w:txbxContent></v:textbox></w:pict></mc:Fallback>"
    "</mc:AlternateContent></w:r><w:r><w:t> after</w:t></w:r></w:p>"
    # 6: simple field
    '<w:p><w:fldSimple w:instr=" DATE \\@ &quot;d MMMM yyyy&quot; ">'
    "<w:r><w:t>1 May 2026</w:t></w:r></w:fldSimple><w:r><w:t> {{ x }}</w:t></w:r></w:p>"
)


@pytest.mark.req("ENG-15", "ENG-17")
def test_paragraph_facts_from_the_dom(tmp_path):
    source = adapter.read_template(with_body(tmp_path, FACTS_BODY))
    body = source.parts[0]
    ps = body.paragraphs
    assert len(ps) == 7
    p0 = ps[0]
    assert p0.raw_text == "{{ party }} see 1.2secret"
    assert p0.style == "Heading1" and p0.numbered
    starts = [a for a in p0.anchors if a["kind"] == "bookmark" and not a.get("end")]
    assert starts == [{"kind": "bookmark", "id": "7", "name": "_Ref1", "pos": 6}]
    assert {"kind": "footnote_ref", "id": "2", "pos": len(p0.raw_text)} in p0.anchors
    assert p0.fields == [
        {"type": "REF", "target": "_Ref1", "instr": "REF _Ref1 \\h", "span": [16, 19]}
    ]
    assert p0.in_field_result == [[16, 19]]
    assert p0.hidden_spans == [[19, 25]]
    assert ps[1].in_content_control and ps[1].data_bound
    assert ps[1].path == "document/sdt0/p0"
    assert ps[2].has_sectpr and not ps[1].has_sectpr
    assert ps[3].raw_text == "Box:  after"  # text-box text is not the owner's
    assert ps[4].in_textbox and ps[5].in_textbox
    assert ps[4].raw_text == ps[5].raw_text == "{{ boxed }}"
    assert ps[4].path == "document/p2/txbx0/p0" and ps[5].path == "document/p2/txbx1/p0"
    assert ps[6].fields[0]["type"] == "DATE" and ps[6].in_field_result == [[0, 10]]
    # The compile-time text still aligns: both text-box copies on their lines.
    ast, n = nodes(body.text)
    assert sorted(x.lineno for x in ast.find_all(n.Name) if x.name == "boxed") == [5, 6]
    assert [x.lineno for x in ast.find_all(n.Name) if x.name == "x"] == [7]


# ----------------------------------------------------------- reader_for


@pytest.mark.req("ENG-15", "ENG-20")
def test_reader_for_uses_the_docxtpl_reader():
    assert reader_for() is adapter.read_template


@pytest.mark.req("ENG-20")
def test_reader_for_reports_missing_lxml(monkeypatch):
    monkeypatch.setattr(
        adapter,
        "available",
        lambda: adapter.Availability(False, False, missing=["lxml"]),
    )
    with pytest.raises(DependencyMissing) as exc:
        reader_for()(CORPUS / "probes/dprobes/d1_split_runs/d1_split_runs.docx")
    assert exc.value.details["needed_for"] == "reading a Word template"


@pytest.mark.req("ENG-15")
def test_known_limit_owner_text_after_a_text_box(tmp_path):
    """Lines cannot go backwards: text of the owning paragraph that FOLLOWS a
    text box lands on the last text-box paragraph's line, not the owner's.
    Pinned so the compiler and the DOC lint know (they should resolve such a
    node by name against the owner when the line's paragraph is in_textbox)."""
    body = (
        '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        "<wps:txbx><w:txbxContent><w:p><w:r><w:t>in box</w:t></w:r></w:p>"
        "</w:txbxContent></wps:txbx></w:drawing></mc:Choice></mc:AlternateContent>"
        "</w:r><w:r><w:t>{{ y }}</w:t></w:r></w:p>"
    )
    part = adapter.read_template(with_body(tmp_path, body)).parts[0]
    ast, n = nodes(part.text)
    (y,) = [x for x in ast.find_all(n.Name) if x.name == "y"]
    assert y.lineno == 2 and part.paragraphs[1].in_textbox
    assert "{{ y }}" in part.paragraphs[0].raw_text


# ------------------------------------- F7: custom and app properties are read


CUSTOM = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
    'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/'
    '2006/docPropsVTypes"><property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" '
    'pid="2" name="Matter"><vt:lpwstr>{{ y }}</vt:lpwstr></property></Properties>'
)


def with_custom(tmp_path: Path) -> Path:
    src = WE / "code_execution" / "p1_src_1.docx"
    with zipfile.ZipFile(src) as z:
        rels = z.read("_rels/.rels").decode()
        ct = z.read("[Content_Types].xml").decode()
    rels = rels.replace(
        "</Relationships>",
        '<Relationship Id="rCu" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/custom-properties" '
        'Target="docProps/custom.xml"/></Relationships>',
    )
    ct = ct.replace(
        "</Types>",
        '<Override PartName="/docProps/custom.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.custom-properties+xml"/></Types>',
    )
    return rebuild(
        src,
        tmp_path / "custom.docx",
        {
            "_rels/.rels": rels.encode(),
            "[Content_Types].xml": ct.encode(),
            "docProps/custom.xml": CUSTOM.encode(),
        },
    )


@pytest.mark.req("ENG-15", "ENG-18")
def test_custom_and_app_properties_are_read_not_rendered(tmp_path):
    """Verifier F7: a tag in a custom property was neither filled nor linted.
    The reader now surfaces custom.xml (and app.xml) as unrendered parts."""
    source = adapter.read_template(with_custom(tmp_path))
    by_part = {p.part: p for p in source.parts}
    custom = by_part["docProps/custom.xml"]
    assert custom.story is Story.DOCPROPS and custom.rendered is False
    assert [(f.path, f.raw_text) for f in custom.paragraphs] == [
        ("custom:Matter", "{{ y }}")
    ]
    app = by_part["docProps/app.xml"]
    assert app.rendered is False and all(
        f.path.startswith("app:") for f in app.paragraphs
    )


@pytest.mark.req("ENG-15", "ENG-17")
def test_a_tag_in_a_custom_property_is_doc020(tmp_path):
    """The existing DOC020 path (word.structure, via the compiler) fires on
    a real file; the custom property is not a field."""
    from coquill_engine.template.compiler import compile_source

    path = with_custom(tmp_path)
    compiled = compile_source(
        adapter.read_template(path), None, pack_name="t", overlay_sha256=None
    )
    doc020 = [f for f in compiled.findings if f.code == "DOC020"]
    assert doc020 and doc020[0].location.part == "docProps/custom.xml"
    assert "y" not in compiled.fields


@pytest.mark.req("ENG-15", "ENG-1")
def test_choice_key_with_an_ampersand_is_read_unescaped(tmp_path):
    """Verifier F3, reader side: `{% if dept == 'R&D' %}` derived the
    choice key `R&amp;D`."""
    from coquill_engine.template.compiler import compile_source

    body = "<w:p><w:r><w:t>{% if dept == 'R&amp;D' %}lab{% endif %}</w:t></w:r></w:p>"
    source = adapter.read_template(with_body(tmp_path, body))
    compiled = compile_source(source, None, pack_name="t", overlay_sha256=None)
    keys = [c.key for c in compiled.fields["dept"].choices]
    assert "R&D" in keys and not any("&amp;" in k for k in keys)


# -------------------------- F7 leftover: tags in parts the renderer never fills

RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
HYPER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"


@pytest.mark.req("ENG-15", "ENG-17")
@pytest.mark.parametrize(
    "target", ["mailto:{{ email }}", "mailto:%7B%7B%20email%20%7D%7D"]
)
def test_tag_in_a_hyperlink_target_is_surfaced(tmp_path, target):
    src = WE / "file_types" / "p10.docx"
    with zipfile.ZipFile(src) as z:
        rels = z.read("word/_rels/document.xml.rels").decode()
    rels = rels.replace(
        "</Relationships>",
        f'<Relationship Id="rH" Type="{HYPER}" Target="{target}" '
        'TargetMode="External"/></Relationships>',
    )
    path = rebuild(
        src, tmp_path / "h.docx", {"word/_rels/document.xml.rels": rels.encode()}
    )
    source = adapter.read_template(path)
    (part,) = [p for p in source.parts if p.part == "word/_rels/document.xml.rels"]
    assert part.story is Story.OTHER and part.rendered is False
    assert [f.raw_text for f in part.paragraphs] == ["mailto:{{ email }}"]
    assert part.paragraphs[0].path.endswith("#Relationship@Target")


@pytest.mark.req("ENG-15", "ENG-17")
@pytest.mark.parametrize(
    "member,xml",
    [
        (
            "word/numbering.xml",
            '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
            '2006/main"><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">'
            '<w:lvlText w:val="{{ n }}."/></w:lvl></w:abstractNum></w:numbering>',
        ),
        (
            "word/settings.xml",
            '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
            '2006/main"><w:docVars><w:docVar w:name="Client" w:val="{{ client }}"/>'
            "</w:docVars></w:settings>",
        ),
        (
            "word/styles.xml",
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
            '2006/main"><w:style w:styleId="S"><w:name w:val="{% if x %}A{% endif %}"/>'
            "</w:style></w:styles>",
        ),
    ],
)
def test_tags_in_other_xml_parts_are_surfaced(tmp_path, member, xml):
    src = WE / "file_types" / "p10.docx"
    path = rebuild(src, tmp_path / "o.docx", {member: xml.encode()})
    source = adapter.read_template(path)
    (part,) = [p for p in source.parts if p.part == member]
    assert part.story is Story.OTHER and part.rendered is False
    assert len(part.paragraphs) == 1 and "{" in part.paragraphs[0].raw_text


@pytest.mark.req("ENG-15")
def test_clean_parts_are_not_surfaced():
    source = adapter.read_template(CORPUS / "spike2/template/template.docx")
    assert [p.part for p in source.parts if p.story is Story.OTHER] == []


@pytest.mark.req("ENG-15", "ENG-17")
def test_tag_in_a_numbering_part_is_doc020(tmp_path):
    from coquill_engine.template.compiler import compile_source

    xml = (
        '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
        '2006/main"><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">'
        '<w:lvlText w:val="{{ n }}."/></w:lvl></w:abstractNum></w:numbering>'
    )
    path = rebuild(
        WE / "file_types" / "p10.docx",
        tmp_path / "n.docx",
        {"word/numbering.xml": xml.encode()},
    )
    compiled = compile_source(
        adapter.read_template(path), None, pack_name="t", overlay_sha256=None
    )
    hits = [f for f in compiled.findings if f.code == "DOC020"]
    assert hits and hits[0].location.part == "word/numbering.xml"
    assert "n" not in compiled.fields


@pytest.mark.req("ENG-3", "ENG-15")
def test_numeric_character_reference_in_a_footnote_tag(tmp_path):
    """Footnotes are patched from their raw bytes, so `&#38;` reaches the
    tag as written; it is unescaped like `&amp;`."""
    src = WE / "code_execution" / "p1_src_1.docx"
    with zipfile.ZipFile(src) as z:
        foot = z.read("word/footnotes.xml").decode()
    foot = foot.replace("{{ party }}", "{% if party == 'R&#38;D' %}LAB{% endif %}")
    path = rebuild(src, tmp_path / "f.docx", {"word/footnotes.xml": foot.encode()})
    part = [p for p in adapter.read_template(path).parts if p.story is Story.FOOTNOTES][
        0
    ]
    assert "'R&D'" in part.text
