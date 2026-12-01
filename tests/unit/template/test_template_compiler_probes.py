"""ENG-1: every construct of the probe corpus is read correctly or rejected
with a coded lint error (report 01 §3.1-3.2; closes D7, D8, issue #16 items 1-2).

The recorded results in ``tests/corpus/probes`` are v3's (wrong) behaviour. The
v4 expectation for each construct is derived from DESIGN §4.3/§5.1 and is
written down here, as a table: construct -> fields (type, reachability) or
lint code. Field notation: ``name: type`` or ``name: type when <src>``; list
item fields are ``list.attr``. Codes list the TPL* findings expected (NAM*
naming notes and DOC* structure findings belong to other packages and are
not asserted here).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import a2_fakes as F
import pytest

from coquill_engine.template.compiler import compile_source

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
PROBE_SCRIPT = CORPUS / "probes" / "probes" / "probe_text.py"


def _text_probes() -> dict[str, str]:
    src = PROBE_SCRIPT.read_text(encoding="utf-8")
    table = ast.literal_eval(re.search(r"P = (\{.*?\n\})", src, re.S).group(1))
    return {k: v[0] for k, v in table.items()}


# construct -> (expected fields, expected TPL codes)
TEXT_EXPECTED: dict[str, tuple[dict[str, str], list[str]]] = {
    # elif: each branch's own condition; the else gets an `other` choice
    "01_elif": (
        {
            "t": "choice[a,b,other]",
            "x_a": "text when t == 'a'",
            "x_b": "text when (not t == 'a') and t == 'b'",
            "x_c": "text when (not t == 'a') and (not t == 'b')",
        },
        [],
    ),
    # if inside for: item fields, the condition stays on the item
    "02_if_in_for": (
        {
            "parties": "list",
            "parties.name": "text",
            "parties.is_company": "boolean",
            "parties.reg_no": "text when p.is_company",
        },
        [],
    ),
    # for inside if: the gate goes onto the list field
    "03_for_in_if": (
        {
            "has_parties": "boolean",
            "parties": "list when has_parties",
            "parties.name": "text",
            "tail": "text",
        },
        [],
    ),
    # if inside if: the inner field needs both
    "04_if_in_if": (
        {
            "a": "boolean",
            "b": "boolean when a",
            "inner": "text when a and b",
            "outer": "text when a",
            "top": "text",
        },
        [],
    ),
    # and / or / not: operands are fields, never the expression text
    "05_and_or": (
        {
            "a": "boolean",
            "b": "boolean",
            "both": "text when a and b",
            "c": "boolean",
            "d": "boolean",
            "either": "text when c or d",
            "e": "boolean",
            "note": "text when not e",
        },
        [],
    ),
    # != and in: a choice; != opens it
    "06_neq_in": (
        {
            "t": "choice[x,a,b,other]",
            "v1": "text when t != 'x'",
            "v2": "text when t in ['a', 'b']",
        },
        [],
    ),
    # filters outside the fixed set are errors; the fields are still read
    "07_filters": ({"name": "text", "party_name": "text"}, ["TPL006", "TPL006"]),
    # arithmetic, ~ and subscripts are errors; |length claims no type
    # (§4.3a: on a printed name it is the character count)
    "08_expressions": ({"items": "text"}, ["TPL009", "TPL015", "TPL015"]),
    # loop.index is a built-in, never a field
    "09_loop_index": ({"items": "list", "items.text": "text"}, []),
    # smart quotes, after docxtpl's clean_tags (the Word path; see below)
    "10_smart_quotes": (
        {
            "jurisdiction": "choice[siac,other]",
            "seat": "text when jurisdiction == 'siac'",
        },
        [],
    ),
    "11_ws_control": ({"a": "boolean", "x_val": "text when a"}, []),
    # set and macros are errors (the macro call is a function call)
    "12_set_macro": ({"full": "text"}, ["TPL002", "TPL003", "TPL005"]),
    "13_for_tuple": ({}, ["TPL007"]),
    "14_for_else": ({"items": "list", "items.n": "text"}, ["TPL008"]),
    "15_dq_nospace": ({"t": "choice[a,other]", "v": "text when t == 'a'"}, []),
    # attribute of a non-loop name: one error per attribute read
    "16_attr_dotted_toplevel": ({}, ["TPL016", "TPL016"]),
    # a tag inside a comment is never asked: warning
    "17_comment": ({"shown": "text"}, ["TPL022"]),
    "18_func_call": ({}, ["TPL005"]),
    "19_unclosed_if": ({}, ["TPL001"]),
    # == 2 makes a number, == true a boolean
    "20_if_eq_number": (
        {
            "count": "number",
            "v": "text when count == 2",
            "flag": "boolean",
            "w": "text when flag == true",
        },
        [],
    ),
}


def summarise(compiled) -> dict[str, str]:
    out: dict[str, str] = {}

    def one(spec) -> str:
        s = spec.type.value
        if spec.choices:
            s += "[" + ",".join(c.key for c in spec.choices) + "]"
        if spec.when is not None:
            s += " when " + spec.when.src
        return s

    for name, spec in compiled.fields.items():
        out[name] = one(spec)
        for attr, item in spec.item_fields.items():
            out[f"{name}.{attr}"] = one(item)
    return out


def tpl_codes(compiled) -> list[str]:
    return sorted(f.code for f in compiled.findings if f.code.startswith("TPL"))


def compile_text(text: str):
    return compile_source(F.body(text), None, pack_name="probe", overlay_sha256=None)


@pytest.mark.req("ENG-1", "ENG-2", "D7", "D8")
@pytest.mark.parametrize("name", sorted(TEXT_EXPECTED))
def test_text_probe(name):
    probes = _text_probes()
    assert set(probes) == set(TEXT_EXPECTED), "probe corpus changed: update the table"
    compiled = compile_text(probes[name])
    fields, codes = TEXT_EXPECTED[name]
    assert summarise(compiled) == fields
    assert tpl_codes(compiled) == sorted(codes)
    for f in compiled.findings:
        if f.code.startswith("TPL"):
            assert f.location is not None and f.location.paragraph == 0


@pytest.mark.req("ENG-1", "D8")
def test_raw_smart_quotes_without_word_preprocessing_are_a_syntax_error():
    # A Markdown/HTML template never gets docxtpl's clean_tags: curly quotes
    # are a Jinja syntax error there (report 01 §3.1), and v4 says so.
    src = F.source(
        F.part(["{% if jurisdiction == “siac” %}{{ seat }}{% endif %}"], xml=False)
    )
    # the fake normalises quotes like docxtpl; undo that to model a raw text
    src.parts[0].text = "{% if jurisdiction == “siac” %}{{ seat }}{% endif %}"
    compiled = compile_source(src, None, pack_name="probe", overlay_sha256=None)
    assert tpl_codes(compiled) == ["TPL001"]


# Word probes (report 01 §3.2), as the §4.2 reader text would present them.
DOCX_PROBES = {
    "d1_split_runs": (
        [
            "This agreement is between {{ party_name }} and {{ counterparty_name }}.",
            "{% if include_warranty %}",
            "Warranty: {{ warranty_terms }}",
            "{% endif %}",
        ],
        {
            "party_name": "text",
            "counterparty_name": "text",
            "include_warranty": "boolean",
            "warranty_terms": "text when include_warranty",
        },
        ["TPL021", "TPL021"],
        [("if", "inline")],
    ),
    "d2_p_tags": (
        [
            "{%p if jurisdiction_type == 'siac' %}",
            "Arbitration seated in {{ seat_city }}.",
            "{%p endif %}",
            "{%p for party in parties_list %}",
            "{{ party.name }}, incorporated in {{ party.place_of_incorporation }}",
            "{%p endfor %}",
            "Signed by {{ signatory_name }}",
        ],
        {
            "jurisdiction_type": "choice[siac,other]",
            "seat_city": "text when jurisdiction_type == 'siac'",
            "parties_list": "list",
            "parties_list.name": "text",
            "parties_list.place_of_incorporation": "text",
            "signatory_name": "text",
        },
        [],
        [("if", "p"), ("for", "p")],
    ),
    "d4_smart_quotes": (
        [
            "{% if jurisdiction_type == “siac” %}",
            "SIAC seat {{ seat_city }}",
            "{% endif %}",
        ],
        {
            "jurisdiction_type": "choice[siac,other]",
            "seat_city": "text when jurisdiction_type == 'siac'",
        },
        ["TPL021", "TPL021"],
        [("if", "inline")],
    ),
}


@pytest.mark.req("ENG-1", "D7", "D8")
@pytest.mark.parametrize("name", sorted(DOCX_PROBES))
def test_docx_probe_with_fake_reader(name):
    paragraphs, fields, codes, tree = DOCX_PROBES[name]
    compiled = compile_source(
        F.body(*paragraphs), None, pack_name=name, overlay_sha256=None
    )
    assert summarise(compiled) == fields
    assert tpl_codes(compiled) == sorted(codes)
    assert [(n.kind, n.block) for n in compiled.tree if n.kind != "out"] == tree


@pytest.mark.req("ENG-1", "D7")
def test_header_footer_footnote_nested_and_properties_all_read():
    src = F.source(
        F.part(["Body {{ client_name }}", "{{ nested_cell_var }}"]),
        F.part(["Ref {{ matter_ref }}"], name="word/header1.xml", story=F.Story.HEADER),
        F.part(["Page {{ firm_name }}"], name="word/footer1.xml", story=F.Story.FOOTER),
        F.part(
            ["Signed for {{ party }}"],
            name="word/footnotes.xml",
            story=F.Story.FOOTNOTES,
        ),
        F.part(
            ["Endnote {{ en_only }}"],
            name="word/endnotes.xml",
            story=F.Story.ENDNOTES,
            rendered=False,
        ),
        F.props(
            {"core:title": "NDA for {{ client_name }}", "core:keywords": "{{ kw }}"}
        ),
    )
    compiled = compile_source(src, None, pack_name="p", overlay_sha256=None)
    # order: body, header, footer, footnotes, docProps; endnotes and
    # unrendered properties never give fields (DOC001/DOC020 are word.structure's)
    assert compiled.order == [
        "client_name",
        "nested_cell_var",
        "matter_ref",
        "firm_name",
        "party",
    ]
    assert compiled.tagged_properties == ["core:title"]
    occ = compiled.fields["client_name"].occurrences
    assert [(o.location.story.value, o.location.paragraph) for o in occ] == [
        ("body", 0),
        ("docprops", 5),
    ]


@pytest.mark.req("ENG-1", "ENG-2")
def test_structure_codes_nested_loop_shadowing_depth_tests_and_sandbox():
    cases = {
        "{% for a in xs %}{% for b in ys %}{{ b.n }}{% endfor %}{% endfor %}": "TPL011",
        "{{ item }}{% for item in xs %}{{ item.n }}{% endfor %}": "TPL019",
        "{% if a %}{% if b %}{% if c %}{% if d %}x{% endif %}{% endif %}{% endif %}{% endif %}": "TPL010",
        "{% if x is defined %}y{% endif %}": "TPL020",
        "{{ loop.index }}": "TPL017",
        "{{ x.__class__ }}": "TPL018",
        "{% include 'other' %}": "TPL004",
        "{% for x in xs if x.ok %}{{ x.n }}{% endfor %}": "TPL015",
        "{% if a %}{{ a }}{% endif %}{% for a in a %}{{ a.n }}{% endfor %}": "TPL012",
    }
    for text, code in cases.items():
        compiled = compile_text(text)
        assert code in tpl_codes(compiled), (text, tpl_codes(compiled))


@pytest.mark.req("ENG-1")
def test_type_derivation_rules():
    compiled = compile_text(
        "{{ start_date }} {{ fee|money }} {{ n|in_words }} {{ when|date('d MMMM yyyy') }}"
        "{{ contact_email }} {{ price_amount }} {% if is_signed %}s{% endif %}"
        "{% if end > start %}x{% endif %}{% if a_date < b %}y{% endif %}"
    )
    types = {n: (s.type.value, s.type_source) for n, s in compiled.fields.items()}
    assert types == {
        "start_date": ("date", "name_suffix"),
        "fee": ("money", "template"),
        "n": ("number", "template"),
        "when": ("date", "template"),
        "contact_email": ("email", "name_suffix"),
        "price_amount": ("money", "name_suffix"),
        "is_signed": ("boolean", "name_suffix"),
        "end": ("number", "template"),
        "start": ("number", "template"),
        "a_date": ("date", "name_suffix"),
        "b": ("date", "template"),
    }
    # a string literal against a number (§4.3a literals): TPL027
    assert "TPL027" in tpl_codes(
        compile_text("{% if x == 'a' %}1{% elif x > 3 %}2{% endif %}")
    )


@pytest.mark.req("ENG-1")
def test_labels_asks_gates_and_groups():
    src = F.source(
        F.part(
            [
                "Parties",
                "{{ counterparty_name }}",
                "Fees",
                "{%p if include_fees %}",
                "{{ fee_amount }}",
                "{%p endif %}",
            ],
            styles={0: "Heading1", 2: "Heading1"},
        ),
        F.part(["{{ matter_ref }}"], name="word/footer1.xml", story=F.Story.FOOTER),
    )
    c = compile_source(src, None, pack_name="p", overlay_sha256=None)
    f = c.fields
    assert f["counterparty_name"].label == "Counterparty name"
    assert f["counterparty_name"].ask == "What is the counterparty name?"
    assert f["include_fees"].ask == "Include fees?"
    assert f["include_fees"].gates == ["fee_amount"]
    assert all(s.required for s in f.values())
    assert [(g.id, g.title, g.fields) for g in c.groups] == [
        ("parties", "Parties", ["counterparty_name"]),
        ("fees", "Fees", ["include_fees", "fee_amount"]),
    ]
    assert f["matter_ref"].group is None and f["matter_ref"].order == 3


@pytest.mark.req("ENG-1")
def test_syntax_error_in_one_part_keeps_the_others():
    src = F.source(
        F.part(["Body {{ a }}"]),
        F.part(["{{ broken"], name="word/footer1.xml", story=F.Story.FOOTER),
    )
    c = compile_source(src, None, pack_name="p", overlay_sha256=None)
    assert list(c.fields) == ["a"]
    assert [(x.code, x.location.part) for x in c.findings if x.code == "TPL001"] == [
        ("TPL001", "word/footer1.xml")
    ]


@pytest.mark.req("ENG-1")
def test_xml_shaped_text_keeps_lineno_equal_to_paragraph():
    paragraphs = ["Intro", "", "{{ a }}", "x {{ b }} y {{ c }}", "", "{{ d }}"]
    c = compile_source(F.body(*paragraphs), None, pack_name="p", overlay_sha256=None)
    where = {n: s.occurrences[0].location.paragraph for n, s in c.fields.items()}
    assert where == {"a": 2, "b": 3, "c": 3, "d": 5}
    assert c.fields["b"].occurrences[0].location.excerpt == "x {{ b }} y {{ c }}"


@pytest.mark.req("ENG-1")
@pytest.mark.parametrize(
    "text",
    [
        "{% if xs|length > 0 %}{% for x in xs %}{{ x.n }}{% endfor %}{% endif %}",
        "{{ xs|length }}{% for x in xs %}{{ x.n }}{% endfor %}",
        "{{ xs|join(', ', attribute='n') }}{% for x in xs %}{{ x.n }}{% endfor %}",
        "{% if xs %}{% for x in xs %}{{ x.n }}{% endfor %}{% endif %}",
    ],
)
def test_list_used_through_filters_or_truth_is_still_a_list(text):
    c = compile_text(text)
    assert c.fields["xs"].type.value == "list"
    assert tpl_codes(c) == []


@pytest.mark.req("ENG-1")
def test_block_kind_after_an_inline_text_box_comes_from_the_owner():
    # §4.2 limit reported by C1: the tag after a text box lands on the text
    # box's last line; the block kind is read from the owning paragraph.
    p = F.part(["{%p if a %}", "box text", "{%p endif %}", "{{ b }}"])
    p.paragraphs[1].in_textbox = True
    p.paragraphs[1].raw_text = "box text"
    p.text = "\n".join(["", "{% if a %}", "{% endif %}", "{{ b }}"])
    c = compile_source(F.source(p), None, pack_name="p", overlay_sha256=None)
    assert [(n.kind, n.block) for n in c.tree if n.kind == "if"] == [("if", "p")]
