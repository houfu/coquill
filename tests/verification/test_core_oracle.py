"""Core oracle: compile, lint and render, judged by reading the .docx back.

Ported from the independent verifier's scripts (compile, lint, render). Every
template is built in code; every output is read with zipfile and ElementTree,
never with the engine's own reader.
"""

from __future__ import annotations

import zipfile

import pytest

from oracle_docx import (
    FN,
    FNREF,
    OFFREL,
    P,
    R,
    TBL,
    WML_CT,
    add_override,
    add_rel,
    check_output_codes,
    compile_only,
    describe,
    footnote,
    go,
    lint_codes,
    make_docx,
    patch_zip,
    rendered_ok,
)

CORE_WARN = "coquill: 3\n"


def _text(c) -> str:
    assert rendered_ok(c), describe(c)
    return c.text()


# --------------------------------------------------------------- C1: DOC022


@pytest.mark.req("ENG-1", "ENG-17")
def test_c1_text_beside_a_paragraph_block_tag_is_doc022(tmp_path):
    """C1 Text beside a {%p %} tag (same paragraph) is lint error DOC022."""
    body = [
        "5. Governing law. {%p if show %}",
        "inner",
        "{%p endif %} The Supplier shall pay {{ fee }}.",
    ]
    assert "DOC022" in lint_codes(tmp_path, "para", body)


@pytest.mark.req("ENG-1", "ENG-17")
def test_c1_text_beside_a_row_block_tag_is_doc022(tmp_path):
    """C1 Text beside a {%tr %} tag (same row) is lint error DOC022."""
    body = TBL(
        [
            [P("Header"), P("H2")],
            [P("{%tr if show %}"), P("Fee payable: {{ fee }}")],
            [P("row"), P("c2")],
            [P("{%tr endif %}"), P("Total due on signing")],
        ]
    )
    assert "DOC022" in lint_codes(tmp_path, "row", body)


@pytest.mark.req("ENG-1", "ENG-17")
def test_c1_picture_beside_a_block_tag_is_doc022(tmp_path):
    """C1 ... a picture there too."""
    drawing = (
        '<w:r><w:drawing><wp:inline><wp:docPr id="1" name="Logo" descr="logo"/>'
        "</wp:inline></w:drawing></w:r>"
    )
    body = f"<w:p>{R('{%p if show %}')}{drawing}</w:p>" + P("in") + P("{%p endif %}")
    assert "DOC022" in lint_codes(tmp_path, "pic", body)


@pytest.mark.req("ENG-1", "ENG-17")
def test_c1_footnote_reference_beside_a_block_tag_is_doc022(tmp_path):
    """C1 ... a footnote reference there too."""
    body = f"<w:p>{R('{%p if show %}')}{FNREF}</w:p>" + P("in") + P("{%p endif %}")
    codes = lint_codes(tmp_path, "fnref", body, footnotes=FN + footnote("a note"))
    assert "DOC022" in codes


@pytest.mark.req("ENG-1", "ENG-17")
def test_c1_field_beside_a_block_tag_is_doc022(tmp_path):
    """C1 ... a field there too."""
    fld = '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    body = f"<w:p>{R('{%p if show %}')}{fld}</w:p>" + P("in") + P("{%p endif %}")
    assert "DOC022" in lint_codes(tmp_path, "field", body)


# ---------------------------------------------------------------- C2, CA1


@pytest.mark.req("ENG-1")
def test_c2_loop_item_fields_named_like_dict_methods_print_their_answers(tmp_path):
    """C2 A loop item field named items, values, keys, copy, get prints the answer."""
    body = [
        "{%p for o in orders %}",
        "N=[{{ o.name }}] items=[{{ o.items }}] values=[{{ o.values }}] "
        "keys=[{{ o.keys }}] copy=[{{ o.copy }}] get=[{{ o.get }}]",
        "{%p endfor %}",
    ]
    row = {
        "name": "N",
        "items": "3 widgets",
        "values": "USD 5",
        "keys": "K1",
        "copy": "2",
        "get": "G",
    }
    c = go(tmp_path, "c2", body, {"orders": [row]})
    assert _text(c) == (
        "N=[N] items=[3 widgets] values=[USD 5] keys=[K1] copy=[2] get=[G]"
    )


@pytest.mark.req("ENG-1")
def test_c2_item_field_named_like_a_dict_mutator_works_in_a_test(tmp_path):
    """C2 (extension) an item field named update/pop tests and prints correctly."""
    body = [
        "{%p for o in orders %}",
        "{% if o.update %}U{% else %}NU{% endif %} "
        "{% if o.pop == 'yes' %}POP{% else %}NOPOP{% endif %} {{ o.name }}",
        "{%p endfor %}",
    ]
    c = go(
        tmp_path, "c2b", body, {"orders": [{"update": "no", "pop": "yes", "name": "N"}]}
    )
    assert _text(c).split() == ["U", "POP", "N"] or _text(c).split() == [
        "NU",
        "POP",
        "N",
    ]


@pytest.mark.req("ENG-1")
def test_ca1_fields_named_like_jinja_globals_print_their_answers(tmp_path):
    """CA1 Fields named range, dict, cycler, joiner, namespace, lipsum, super, caller, varargs, kwargs print their answers."""
    names = [
        "range",
        "dict",
        "cycler",
        "joiner",
        "namespace",
        "lipsum",
        "super",
        "caller",
        "varargs",
        "kwargs",
    ]
    body = [f"{n}=[{{{{ {n} }}}}]" for n in names]
    c = go(tmp_path, "ca1", body, {n: n.upper() for n in names})
    assert _text(c) == "\n".join(f"{n}=[{n.upper()}]" for n in names)


# ------------------------------------------------------------- C3, C5, C8


@pytest.mark.req("ENG-1")
def test_c3_ampersand_in_a_tag_literal_compares_and_prints(tmp_path):
    """C3 {% if t|upper == 'R&D' %}A{% else %}B{% endif %} with t=R&D prints A."""
    body = ["{% if t|upper == 'R&D' %}A{% else %}B{% endif %}"]
    c = go(tmp_path, "c3a", body, {"t": "R&D"})
    assert _text(c) == "A"


@pytest.mark.req("ENG-1")
def test_c3_join_with_an_ampersand_separator_prints_x_and_y(tmp_path):
    """C3 join(', ', ' & ', 'name') prints X & Y."""
    body = [
        "{{ people|join(', ', ' & ', 'name') }}",
        "{%p for p in people %}",
        "{{ p.name }}",
        "{%p endfor %}",
    ]
    c = go(tmp_path, "c3b", body, {"people": [{"name": "X"}, {"name": "Y"}]})
    assert _text(c).split("\n")[0] == "X & Y"


@pytest.mark.req("ENG-1")
@pytest.mark.parametrize(
    "tag", ["{{r x }}", "{{p x }}", "{% cellbg x %}", "{% colspan n %}"]
)
def test_c4_docxtpl_only_tag_forms_are_tpl024(tmp_path, tag):
    """C4 {{r x }}, {{p x }}, {% cellbg x %}, {% colspan n %} are TPL024."""
    assert "TPL024" in lint_codes(tmp_path, "c4", [f"A {tag} B"])


@pytest.mark.req("ENG-1", "ENG-3")
def test_c5_a_no_answer_omits_the_clause_and_prints_no(tmp_path):
    """C5 {% if has_guarantor %}CLAUSE{% endif %} Guarantor: {{ has_guarantor }} with answer No omits the clause and prints No."""
    body = ["{% if has_guarantor %}CLAUSE{% endif %} Guarantor: {{ has_guarantor }}"]
    c = go(tmp_path, "c5", body, {"has_guarantor": "No"})
    text = _text(c)
    assert "CLAUSE" not in text
    assert text.strip() == "Guarantor: No"


@pytest.mark.req("ENG-1", "ENG-3")
def test_c5_a_text_field_tested_and_printed_warns_tpl025(tmp_path):
    """C5 A non-prefixed field tested and printed is text with warning TPL025."""
    body = ["{% if guarantor %}CLAUSE{% endif %} Guarantor: {{ guarantor }}"]
    c = compile_only(tmp_path, "c5b", body)
    assert c.compiled is not None, describe(c)
    assert "TPL025" in {f.code for f in c.compiled.findings}
    assert c.compiled.fields["guarantor"].type.value == "text"


@pytest.mark.req("ENG-1")
def test_c8_self_is_tpl023(tmp_path):
    """C8 {{ self }} is TPL023."""
    assert "TPL023" in lint_codes(tmp_path, "c8", ["{{ self }}"])


# --------------------------------------------------------------------- C6


@pytest.mark.req("ENG-17")
def test_c6_a_row_with_no_cell_is_out011(tmp_path):
    """C6 A row left with no cell is OUT011."""
    path = tmp_path / "norow.docx"
    body = "<w:tbl><w:tblPr/><w:tblGrid/><w:tr><w:tc><w:tcPr/>" + P(
        "a"
    ) + "</w:tc></w:tr>" "<w:tr></w:tr></w:tbl>" + P("x")
    make_docx(path, body, raw_body=True)
    assert "OUT011" in check_output_codes(path)


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize("story", ["header", "footer", "footnote"])
def test_c6_an_emptied_header_footer_or_footnote_is_out012(tmp_path, story):
    """C6 an emptied header, footer or footnote is OUT012."""
    path = tmp_path / f"empty_{story}.docx"
    if story == "header":
        make_docx(path, ["x"], headers=[""])
    elif story == "footer":
        make_docx(path, ["x"], footers=[""])
    else:
        make_docx(
            path,
            P("x").replace("</w:p>", FNREF + "</w:p>"),
            footnotes=FN + '<w:footnote w:id="1"></w:footnote>',
        )
    assert "OUT012" in check_output_codes(path)


@pytest.mark.req("ENG-17")
@pytest.mark.parametrize("story", ["header", "footer", "footnote"])
def test_c6_a_condition_that_can_empty_a_story_is_doc023(tmp_path, story):
    """C6 (DOC023 at compile) a header, footer or footnote wholly inside a block."""
    inner = P("{%p if show %}") + P("Confidential") + P("{%p endif %}")
    if story == "header":
        codes = lint_codes(tmp_path, "d23h", ["b"], headers=[inner])
    elif story == "footer":
        codes = lint_codes(tmp_path, "d23f", ["b"], footers=[inner])
    else:
        fn = '<w:footnote w:id="1">' + inner + "</w:footnote>"
        codes = lint_codes(
            tmp_path,
            "d23n",
            P("b").replace("</w:p>", FNREF + "</w:p>"),
            footnotes=FN + fn,
        )
    assert "DOC023" in codes


@pytest.mark.req("ENG-17")
def test_c6_a_bookmark_start_with_no_end_is_out006(tmp_path):
    """C6 a bookmark start with no end is OUT006."""
    path = tmp_path / "bm.docx"
    make_docx(
        path,
        '<w:p><w:bookmarkStart w:id="1" w:name="Orphan"/><w:r><w:t>x</w:t></w:r></w:p>',
    )
    assert "OUT006" in check_output_codes(path)


@pytest.mark.req("ENG-17")
def test_c6_a_bookmark_split_by_a_condition_is_doc024(tmp_path):
    """C6 (DOC024 at compile) a bookmark whose start and end fall either side of a condition."""
    # the start is inside the opening paragraph's condition scope, the end outside it
    body = (
        P("{%p if show %}")
        + '<w:p><w:bookmarkStart w:id="1" w:name="Clause5"/><w:r><w:t>in</w:t></w:r></w:p>'
        + P("{%p endif %}")
        + '<w:p><w:r><w:t>end</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
    )
    assert "DOC024" in lint_codes(tmp_path, "d24", body)


# --------------------------------------------------------------------- C7


def _custom_props(name_value: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="Client">'
        f"<vt:lpwstr>{name_value}</vt:lpwstr></property></Properties>"
    ).encode()


def _with_custom(path, value: str):
    patch_zip(
        path,
        {
            "[Content_Types].xml": add_override(
                "/docProps/custom.xml",
                "application/vnd.openxmlformats-officedocument.custom-properties+xml",
            ),
            "_rels/.rels": add_rel(
                "rId8", OFFREL + "/custom-properties", "docProps/custom.xml"
            ),
        },
        {"docProps/custom.xml": _custom_props(value)},
    )


def _lint_patched(tmp_path, name, patch):
    from oracle_docx import Case

    c = Case(tmp_path, name)
    make_docx(c.template, ["b {{ x }}"])
    patch(c.template)
    c.compile(allow_errors=True)
    assert c.compiled is not None, describe(c)
    return {f.code for f in c.compiled.findings}


def _numbering(path):
    num = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:lvlText w:val="{{ x }}."/></w:lvl>'
        '</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
    ).encode()
    patch_zip(
        path,
        {
            "[Content_Types].xml": add_override(
                "/word/numbering.xml", WML_CT + ".numbering+xml"
            ),
            "word/_rels/document.xml.rels": add_rel(
                "rId40", OFFREL + "/numbering", "numbering.xml"
            ),
        },
        {"word/numbering.xml": num},
    )


def _settings_docvar(path):
    st = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docVars><w:docVar w:name="Client" w:val="{{ x }}"/></w:docVars></w:settings>'
    ).encode()
    patch_zip(
        path,
        {
            "[Content_Types].xml": add_override(
                "/word/settings.xml", WML_CT + ".settings+xml"
            ),
            "word/_rels/document.xml.rels": add_rel(
                "rId41", OFFREL + "/settings", "settings.xml"
            ),
        },
        {"word/settings.xml": st},
    )


def _styles_name(path):
    st = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:styleId="Custom1"><w:name w:val="Clause {{ x }}"/></w:style>'
        "</w:styles>"
    ).encode()
    patch_zip(
        path,
        {
            "[Content_Types].xml": add_override(
                "/word/styles.xml", WML_CT + ".styles+xml"
            ),
            "word/_rels/document.xml.rels": add_rel(
                "rId42", OFFREL + "/styles", "styles.xml"
            ),
        },
        {"word/styles.xml": st},
    )


def _hyperlink_target(path):
    patch_zip(
        path,
        {
            "word/_rels/document.xml.rels": add_rel(
                "rId50",
                OFFREL + "/hyperlink",
                "https://example.com/{{ x }}",
                external=True,
            )
        },
    )


@pytest.mark.req("ENG-15")
@pytest.mark.parametrize(
    "what,patch",
    [
        ("custom", lambda p: _with_custom(p, "{{ x }}")),
        ("hyperlink", _hyperlink_target),
        ("numbering", _numbering),
        ("docvar", _settings_docvar),
        ("style", _styles_name),
    ],
)
def test_c7_a_tag_in_an_unfilled_object_is_doc020(tmp_path, what, patch):
    """C7 A tag in docProps/custom.xml, a hyperlink target, numbering text, a document variable or a style name is DOC020."""
    assert "DOC020" in _lint_patched(tmp_path, f"c7_{what}", patch)


# --------------------------------------------------------------- C9, C10


@pytest.mark.req("ENG-4")
def test_c9_equal_money_amounts_take_the_equal_branch(tmp_path):
    """C9 paid_amount == invoice_total, both SGD 1,000.00, takes the equal branch."""
    body = [
        "{% if paid_amount == invoice_total %}PAID IN FULL{% else %}BALANCE DUE{% endif %}"
        " ({{ paid_amount }} of {{ invoice_total }})"
    ]
    c = go(
        tmp_path,
        "c9",
        body,
        {"paid_amount": "SGD 1,000.00", "invoice_total": "SGD 1,000.00"},
    )
    assert _text(c).startswith("PAID IN FULL")


@pytest.mark.req("ENG-4")
def test_c9_money_against_number_in_a_comparison_is_tpl027(tmp_path):
    """C9 Money against number in a comparison is TPL027."""
    body = ["{% if fee > limit %}OVER{% else %}UNDER{% endif %}"]
    overlay = "coquill: 3\nfields:\n  fee: {type: money, currency: SGD}\n  limit: {type: number}\n"
    assert "TPL027" in lint_codes(tmp_path, "c9b", body, overlay)


@pytest.mark.req("ENG-17")
def test_c10_inline_if_in_a_cell_closed_in_a_later_paragraph_is_doc025(tmp_path):
    """C10 An inline {% if %} in a table cell whose {% endif %} is in a later body paragraph is DOC025."""
    body = TBL([[P("A {% if show %}")]]) + P("{% endif %} after") + P("LATER TEXT")
    assert "DOC025" in lint_codes(tmp_path, "c10", body)


# -------------------------------------------------------------------- C11


_SKIP_TEXT = (
    "{% if k == 'x' %}EQ{% endif %}|{% if k != 'x' %}NE{% endif %}|"
    "{% if k in ['x'] %}IN{% endif %}|{% if k not in ['x'] %}NOTIN{% endif %}"
)


@pytest.mark.req("ENG-4")
def test_c11_comparisons_with_a_skipped_optional_are_false(tmp_path):
    """C11 Every comparison with a skipped optional value is false (==, !=, in); not in is true (documented)."""
    c = go(
        tmp_path,
        "c11a",
        [_SKIP_TEXT],
        {"k": ("skip",)},
        "coquill: 3\nfields:\n  k: {required: false}\n",
    )
    assert _text(c) == "|||NOTIN"


@pytest.mark.req("ENG-4")
def test_c11_ordered_comparisons_with_a_skipped_optional_are_false(tmp_path):
    """C11 Every comparison with a skipped optional value is false (<, >)."""
    body = [
        "{% if a_date < b_date %}LT{% endif %}|{% if a_date > b_date %}GT{% endif %}|"
        "{% if b_date > a_date %}GT2{% endif %}|{% if b_date < a_date %}LT2{% endif %}"
    ]
    c = go(
        tmp_path,
        "c11b",
        body,
        {"a_date": ("skip",), "b_date": "2026-01-01"},
        "coquill: 3\nfields:\n  a_date: {required: false}\n",
    )
    assert _text(c) == "|||"


@pytest.mark.req("ENG-4")
def test_c11_skipped_against_skipped_is_false(tmp_path):
    """C11 ... including skipped against skipped."""
    body = [
        "{% if signing_date == effective_date %}SAME{% else %}DIFFERENT{% endif %}"
        "{% if signing_date != effective_date %}NE{% endif %}"
    ]
    overlay = (
        "coquill: 3\nfields:\n  signing_date: {required: false}\n"
        "  effective_date: {required: false}\n"
    )
    c = go(
        tmp_path,
        "c11c",
        body,
        {"signing_date": ("skip",), "effective_date": ("skip",)},
        overlay,
    )
    assert _text(c) == "DIFFERENT"


@pytest.mark.req("ENG-4")
def test_c11_a_skipped_value_in_a_loop_item_behaves_the_same(tmp_path):
    """C11 (loop) not in on a skipped item field is true; == is false."""
    body = [
        "{%p for m in ms %}",
        "{% if m.k == 'x' %}EQ{% endif %}{% if m.k not in ['x'] %}NOTIN{% endif %}",
        "{%p endfor %}",
    ]
    overlay = "coquill: 3\nfields:\n  ms:\n    fields:\n      k: {required: false}\n"
    c = go(tmp_path, "c11d", body, {"ms": [{"k": ("skip",)}]}, overlay)
    assert _text(c) == "NOTIN"


# -------------------------------------------------------------------- C12


_C12_BODY = ["Law: {{ law }}", "Name: {{ nm }}"]
_C12_OVERLAY = (
    "coquill: 3\nfields:\n  law:\n    choices:\n      sg: {label: Singapore}\n"
    "      uk: {label: England}\n"
)


@pytest.mark.req("ENG-2")
@pytest.mark.parametrize(
    "case,answers",
    [
        ("undeclared_choice", {"law": ("raw", "mars"), "nm": "Acme"}),
        ("null_value", {"law": ("raw", None), "nm": "Acme"}),
        ("empty_required_text", {"law": "sg", "nm": ("raw", "")}),
        ("required_marked_skipped", {"law": "sg", "nm": ("skip",)}),
    ],
)
def test_c12_a_stored_value_outside_the_declared_set_is_a_gap(tmp_path, case, answers):
    """C12 A stored value outside the template's declared set is a gap; nothing renders."""
    c = go(tmp_path, f"c12_{case}", _C12_BODY, answers, _C12_OVERLAY)
    assert c.compile_error is None, describe(c)
    assert c.render_error is not None, "rendered although the value is a gap"
    assert not list((c.dir.parent / "out").rglob("*.docx"))


# -------------------------------------------------------------------- C13

_AMP = "Smith & Sons <UK> Ltd"


def _part_text(c, part: str) -> str:
    return "\n".join(c.parts()[part])


@pytest.mark.req("ENG-1", "ENG-15")
def test_c13_ampersands_and_angle_brackets_survive_in_every_story(tmp_path):
    """C13 Smith & Sons <UK> Ltd renders intact in body, header, footer, footnote, table cell, loop."""
    body = (
        P("Body: {{ x }}")
        + P("Note").replace("</w:p>", FNREF + "</w:p>")
        + TBL([[P("Cell: {{ x }}")]])
        + P("{%p for p in people %}")
        + P("Loop: {{ p.name }}")
        + P("{%p endfor %}")
    )
    c = go(
        tmp_path,
        "c13",
        body,
        {"x": _AMP, "people": [{"name": _AMP}]},
        headers=[P("Header: {{ x }}")],
        footers=[P("Footer: {{ x }}")],
        footnotes=FN + footnote("Footnote: {{ x }}"),
    )
    assert rendered_ok(c), describe(c)
    assert c.parts()["_problems"] == []
    assert f"Body: {_AMP}" in c.body()
    assert f"Cell: {_AMP}" in c.body()
    assert f"Loop: {_AMP}" in c.body()
    assert f"Header: {_AMP}" in _part_text(c, "word/header1.xml")
    assert f"Footer: {_AMP}" in _part_text(c, "word/footer1.xml")
    assert f"Footnote: {_AMP}" in _part_text(c, "word/footnotes.xml")


@pytest.mark.req("ENG-1", "ENG-15")
def test_c13_ampersand_survives_in_the_document_title(tmp_path):
    """C13 ... and the document title."""
    c = go(
        tmp_path,
        "c13t",
        ["b {{ x }}"],
        {"x": _AMP},
        core={"title": "Agreement with {{ x }}"},
    )
    assert rendered_ok(c), describe(c)
    assert c.parts()["_core"]["title"] == f"Agreement with {_AMP}"


@pytest.mark.req("ENG-1", "ENG-2")
def test_c13_a_missing_required_value_refuses(tmp_path):
    """C13 A missing required value refuses."""
    c = go(tmp_path, "c13m", ["b {{ x }} {{ y }}"], {"x": "XV"})
    assert c.render_error is not None, describe(c)


@pytest.mark.req("ENG-1", "ENG-3")
def test_c13_a_text_answer_no_stays_no(tmp_path):
    """C13 A text answer No stays No."""
    c = go(tmp_path, "c13n", ["Reply: {{ reply }}"], {"reply": "No"})
    assert _text(c) == "Reply: No"


@pytest.mark.req("ENG-1", "ENG-15")
def test_c13_an_answer_holding_tag_syntax_prints_literally_once(tmp_path):
    """C13 An answer containing {{ 7*7 }} prints literally, once, in a two-section document."""
    section = (
        '<w:p><w:pPr><w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:pPr>'
        "<w:r><w:t>end of section one</w:t></w:r></w:p>"
    )
    body = P("A: {{ x }}") + section + P("Second section")
    c = go(tmp_path, "c13s", body, {"x": "{{ 7*7 }}"})
    text = _text(c)
    assert text.count("{{ 7*7 }}") == 1
    assert "49" not in text


@pytest.mark.req("ENG-18")
def test_c14_custom_document_properties_are_absent_from_the_output(tmp_path):
    """C14 Custom document properties are absent from an output unless the overlay keeps them."""
    from oracle_docx import Case

    c = Case(tmp_path, "c14")
    make_docx(c.template, ["b {{ x }}"])
    _with_custom(c.template, "Acme Holdings")
    c.compile().answer({"x": "XV"}).render()
    assert rendered_ok(c), describe(c)
    with zipfile.ZipFile(c.docx) as z:
        names = z.namelist()
        custom = (
            z.read("docProps/custom.xml").decode()
            if "docProps/custom.xml" in names
            else ""
        )
    assert "Acme Holdings" not in custom
    assert "Client" not in custom


@pytest.mark.req("ENG-18")
def test_c14_the_overlay_can_keep_a_custom_property(tmp_path):
    """C14 ... unless the overlay keeps them."""
    from oracle_docx import Case

    c = Case(tmp_path, "c14k")
    make_docx(c.template, ["b {{ x }}"])
    _with_custom(c.template, "Acme Holdings")
    (c.dir / "coquill.yaml").write_text(
        'coquill: 3\nscrub:\n  keep: ["custom:Client"]\n', encoding="utf-8"
    )
    c.compile().answer({"x": "XV"}).render()
    assert rendered_ok(c), describe(c)
    with zipfile.ZipFile(c.docx) as z:
        assert "Acme Holdings" in z.read("docProps/custom.xml").decode()


# ------------------------------------------------------------ CA2 to CA8


@pytest.mark.req("ENG-1")
def test_ca2_length_of_a_text_field_prints_the_character_count(tmp_path):
    """CA2 {{ notes }} ({{ notes|length }} chars) prints the character count."""
    c = go(
        tmp_path,
        "ca2",
        ["{{ notes }} ({{ notes|length }} chars)"],
        {"notes": "Hello there"},
    )
    assert _text(c) == "Hello there (11 chars)"


_TR_LOOP = TBL(
    [
        [P("{%tr for i in xs %}")],
        [P("{{ i.n }}")],
        [P("{%tr endfor %}")],
    ]
)


@pytest.mark.req("ENG-17")
def test_ca3_a_table_row_loop_with_a_required_list_compiles_and_renders(tmp_path):
    """CA3 A table whose rows are {%tr for i in xs %} / {{ i.n }} / {%tr endfor %} with xs required compiles and renders."""
    c = go(tmp_path, "ca3", _TR_LOOP, {"xs": [{"n": "alpha"}, {"n": "beta"}]})
    assert rendered_ok(c), describe(c)
    assert c.body() == ["alpha", "beta"]


@pytest.mark.req("ENG-1")
def test_ca4_join_with_an_attribute_makes_a_list_with_that_item_field(tmp_path):
    """CA4 {{ people|join(', ', ' and ', 'name') }} makes people a list with item field name."""
    c = compile_only(tmp_path, "ca4", ["{{ people|join(', ', ' and ', 'name') }}"])
    assert c.compiled is not None, describe(c)
    spec = c.compiled.fields["people"]
    assert spec.type.value == "list"
    assert "name" in spec.item_fields
    c2 = go(
        tmp_path,
        "ca4r",
        ["{{ people|join(', ', ' and ', 'name') }}"],
        {"people": [{"name": "Alice"}, {"name": "Bob"}, {"name": "Cy"}]},
    )
    assert _text(c2) == "Alice, Bob and Cy"


@pytest.mark.req("ENG-4")
def test_ca5_two_overlay_dates_in_an_ordered_comparison_compile_and_render(tmp_path):
    """CA5 {% if completion > longstop %} with both typed date in the overlay compiles and renders."""
    overlay = (
        "coquill: 3\nfields:\n  completion: {type: date}\n  longstop: {type: date}\n"
    )
    body = ["{% if completion > longstop %}LATE{% else %}ON TIME{% endif %}"]
    c = go(
        tmp_path,
        "ca5",
        body,
        {"completion": "2027-02-01", "longstop": "2027-01-01"},
        overlay,
    )
    assert _text(c) == "LATE"


@pytest.mark.req("ENG-4")
def test_ca6_comparing_with_an_iso_date_literal_makes_the_field_a_date(tmp_path):
    """CA6 {% if start >= '2026-06-01' %} makes start a date."""
    c = compile_only(
        tmp_path, "ca6", ["{% if start >= '2026-06-01' %}H2{% else %}H1{% endif %}"]
    )
    assert c.compiled is not None, describe(c)
    assert c.compiled.fields["start"].type.value == "date"


@pytest.mark.req("ENG-17")
def test_ca7_blocks_across_paragraphs_cells_and_tables_have_no_doc025(tmp_path):
    """CA7 A block spanning several paragraphs inside one cell; a block around a whole table; nested blocks; {%p %} and {%tr %} blocks: no DOC025."""
    in_cell = TBL(
        [
            [
                P("Label")
                + P("{%p if show %}")
                + P("first")
                + P("second")
                + P("{%p endif %}")
            ]
        ]
    )
    around_table = P("{%p if show %}") + TBL([[P("T1"), P("T2")]]) + P("{%p endif %}")
    nested = (
        P("{%p if show %}")
        + P("{%p if deep %}")
        + P("deeper")
        + P("{%p endif %}")
        + P("{%p endif %}")
    )
    tr_block = TBL(
        [
            [P("{%tr if show %}")],
            [P("shown row")],
            [P("{%tr endif %}")],
            [P("always")],
        ]
    )
    for name, body in [
        ("cell", in_cell),
        ("table", around_table),
        ("nested", nested),
        ("trblock", tr_block),
    ]:
        assert "DOC025" not in lint_codes(tmp_path, f"ca7_{name}", body), name
    c = go(tmp_path, "ca7_cell_yes", in_cell, {"show": "yes"})
    assert c.body() == ["Label", "first", "second"]
    c = go(tmp_path, "ca7_cell_no", in_cell, {"show": "no"})
    assert rendered_ok(c), describe(c)
    assert "first" not in c.text()
    c = go(tmp_path, "ca7_tr_no", tr_block, {"show": "no"})
    assert c.body() == ["always"]
    c = go(tmp_path, "ca7_tr_yes", tr_block, {"show": "yes"})
    assert c.body() == ["shown row", "always"]
    c = go(tmp_path, "ca7_tbl_yes", around_table, {"show": "yes"})
    assert c.body() == ["T1", "T2"]
    c = go(tmp_path, "ca7_tbl_no", around_table, {"show": "no"})
    assert "T1" not in c.text()


@pytest.mark.req("ENG-17")
def test_ca8_a_bookmark_enclosing_a_whole_condition_has_no_doc024(tmp_path):
    """CA8 A bookmark that encloses a whole condition: no DOC024."""
    body = '<w:p><w:bookmarkStart w:id="1" w:name="Clause5"/><w:r><w:t>5. {% if show %}optional {{ x }}{% endif %} end</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
    assert "DOC024" not in lint_codes(tmp_path, "ca8a", body)
    body2 = (
        '<w:p><w:bookmarkStart w:id="1" w:name="Sec"/><w:r><w:t>Heading</w:t></w:r></w:p>'
        + P("{%p if show %}")
        + P("opt")
        + P("{%p endif %}")
        + '<w:p><w:r><w:t>tail</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
    )
    assert "DOC024" not in lint_codes(tmp_path, "ca8b", body2)
    c = go(tmp_path, "ca8r", body, {"show": "no", "x": "X"})
    assert rendered_ok(c), describe(c)
    assert c.body() == ["5.  end"]


# ------------------------------------------------------------ OPEN: CO1-7

_D5 = "5 December 2026"


@pytest.mark.xfail(
    strict=True,
    reason="CO1: a field's type depends on the order the comparisons appear in",
)
@pytest.mark.req("ENG-4")
def test_co1_a_chain_of_date_comparisons_does_not_depend_on_order(tmp_path):
    """CO1 delivery == completion then later completion == signing_date, all 5 December 2026, must print SAME."""
    body = [
        "{% if delivery == completion %}SAME{% else %}DIFF{% endif %}",
        "{% if completion == signing_date %}SIGNED{% endif %}",
    ]
    c = go(
        tmp_path,
        "co1",
        body,
        {"delivery": _D5, "completion": _D5, "signing_date": _D5},
    )
    assert rendered_ok(c), describe(c)
    assert c.body()[0] == "SAME"


@pytest.mark.xfail(
    strict=True,
    reason="CO2: a loop item date compared with a top-level or item field prints the wrong branch",
)
@pytest.mark.req("ENG-4")
def test_co2_dates_in_a_loop_compare_by_value(tmp_path):
    """CO2 m.due_date == completion with both 5 December 2026 prints due on completion; m.start_date == m.finish prints ONE DAY."""
    body = [
        "{%p for m in ms %}",
        "{% if m.due_date == completion %}due on completion{% else %}due {{ m.due_date }}{% endif %}",
        "{% if m.start_date == m.finish %}ONE DAY{% else %}MULTI{% endif %}",
        "{%p endfor %}",
    ]
    ms = [
        {"due_date": _D5, "start_date": _D5, "finish": _D5},
    ]
    c = go(tmp_path, "co2", body, {"ms": ms, "completion": _D5})
    assert rendered_ok(c), describe(c)
    assert c.body() == ["due on completion", "ONE DAY"]


@pytest.mark.xfail(
    strict=True,
    reason="CO3: a date compared with a money field through a chain is not a compile error",
)
@pytest.mark.req("ENG-4")
def test_co3_a_chain_that_mixes_date_and_money_is_tpl027(tmp_path):
    """CO3 {% if a == b %}...{% if b == c_date %}...{% if a == fee_amount %} must be a compile error (TPL027)."""
    body = [
        "{% if a == b %}1{% endif %}",
        "{% if b == c_date %}2{% endif %}",
        "{% if a == fee_amount %}3{% endif %}",
    ]
    c = compile_only(tmp_path, "co3", body)
    assert c.compile_error is not None, "compiled although a date meets a money field"
    assert "TPL027" in c.compile_codes()


_CO4A = (
    "coquill: 3\nrules:\n  - id: order\n    check: end >= start_date\n"
    "    message: The end cannot come before the start.\n    severity: error\n"
)
_CO4B = (
    "coquill: 3\nrules:\n  - id: cap\n    check: qty <= 10\n"
    "    message: Quantity above ten.\n    severity: error\n"
)


def _fired(c) -> list[str]:
    from coquill_engine.render.checks import evaluate_rules

    return [f.subject for f in evaluate_rules(c.job, c.compiled)]


@pytest.mark.req("ENG-4")
def test_co4_a_rule_comparing_a_date_with_an_untyped_end_fires(tmp_path):
    """CO4 check: end >= start_date with start_date=2026-01-01, end=1 December 2025 must fire and refuse finish."""
    c = go(
        tmp_path,
        "co4a",
        ["Starts {{ start_date }}, ends {{ end }}."],
        {"start_date": "2026-01-01", "end": "1 December 2025"},
        _CO4A,
    )
    assert c.compiled is not None, describe(c)
    assert "order" in _fired(c)
    assert c.render_error is not None, "rendered despite a failing error rule"


@pytest.mark.req("ENG-4")
def test_co4_a_rule_comparing_a_number_with_a_literal_fires(tmp_path):
    """CO4 check: qty <= 10 with answer 500 must fire."""
    c = go(tmp_path, "co4b", ["Quantity: {{ qty }}"], {"qty": "500"}, _CO4B)
    assert c.compiled is not None, describe(c)
    assert "cap" in _fired(c)
    assert c.render_error is not None, "rendered despite a failing error rule"


@pytest.mark.xfail(
    strict=True,
    reason="CO5: comparing with an ISO literal turns a date field into a choice",
)
@pytest.mark.req("ENG-4")
def test_co5_a_date_compared_with_an_iso_literal_stays_a_date(tmp_path):
    """CO5 start_date == '2026-01-02' keeps start_date a date; the answer 2 Jan 2026 prints EQ."""
    body = ["{% if start_date == '2026-01-02' %}EQ{% endif %} {{ start_date }}"]
    c = compile_only(tmp_path, "co5", body)
    assert c.compiled is not None, describe(c)
    assert c.compiled.fields["start_date"].type.value == "date"
    c2 = go(tmp_path, "co5r", body, {"start_date": "2 Jan 2026"})
    assert rendered_ok(c2), describe(c2)
    assert c2.body()[0].startswith("EQ")


@pytest.mark.xfail(
    strict=True,
    reason="CO6: an optional header row block before a required row loop is wrongly refused",
)
@pytest.mark.req("ENG-17")
def test_co6_an_optional_row_block_before_a_required_row_loop_renders(tmp_path):
    """CO6 {%tr if show %} Header {%tr endif %} then {%tr for i in xs %}, xs required, must compile and render."""
    body = TBL(
        [
            [P("{%tr if show %}")],
            [P("Header")],
            [P("{%tr endif %}")],
            [P("{%tr for i in xs %}")],
            [P("{{ i.n }}")],
            [P("{%tr endfor %}")],
        ]
    )
    c = go(tmp_path, "co6", body, {"show": "yes", "xs": [{"n": "a"}, {"n": "b"}]})
    assert rendered_ok(c), describe(c)
    assert c.body() == ["Header", "a", "b"]


@pytest.mark.req("ENG-17")
def test_co7_a_block_split_across_two_footnotes_is_doc025(tmp_path):
    """CO7 Footnote 1 holds `one {% if show %}`, footnote 2 holds `{% endif %} two`: a compile error (DOC025)."""
    ref2 = '<w:r><w:footnoteReference w:id="2"/></w:r>'
    body = P("b").replace("</w:p>", FNREF + "</w:p>") + P("c").replace(
        "</w:p>", ref2 + "</w:p>"
    )
    fns = (
        FN
        + '<w:footnote w:id="1">'
        + P("one {% if show %}")
        + "</w:footnote>"
        + '<w:footnote w:id="2">'
        + P("{% endif %} two")
        + "</w:footnote>"
    )
    c = compile_only(tmp_path, "co7", body, footnotes=fns)
    assert c.compile_error is not None, "compiled a block split across footnotes"
    assert "DOC025" in c.compile_codes()
