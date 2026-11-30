"""Regression tests for the independent verifier's findings F2-F12 (A2's half).

Each test reproduces the verifier's case; each failed before the fix."""

from __future__ import annotations

from pathlib import Path

import a2_fakes as F
import pytest

from coquill_engine.schema.common import Severity
from coquill_engine.template.compiler import compile_source

CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def reader_or_skip():
    from coquill_engine.word import adapter

    if not adapter.available().can_read:  # pragma: no cover
        pytest.skip("Word reader not available")


def compile_docx(path, overlay=None):
    reader_or_skip()
    return compile_source(
        F.read_docx(path),
        overlay,
        pack_name="v",
        overlay_sha256="x" if overlay else None,
    )


def compile_text(*paragraphs, overlay=None):
    return compile_source(
        F.body(*paragraphs),
        overlay,
        pack_name="v",
        overlay_sha256="x" if overlay else None,
    )


def overlay(text: str):
    from coquill_engine.template.overlay import parse_overlay

    ov, findings = parse_overlay('coquill: "3"\n' + text)
    assert not [f for f in findings if f.severity is Severity.ERROR], findings
    return ov


def codes(c) -> list[str]:
    return [f.code for f in c.findings]


# F4 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-17")
@pytest.mark.parametrize(
    "body,table",
    [
        (["A {{r x }} B"], None),
        (["{{p y }}"], None),
        (["{%r if a %}A{%r endif %}"], None),
        ([], [["{{tr z }}"]]),
        ([], [["{{tc z }}"]]),
        ([], [["{% cellbg x %}text"]]),
        ([], [["{% colspan n %}text"]]),
        ([], [["{% hm %}text"]]),
        ([], [["{% vm %}text"]]),
    ],
)
def test_f4_docxtpl_only_tag_forms_are_tpl024(tmp_path, body, table):
    reader_or_skip()
    path = F.make_docx(tmp_path / "t.docx", body, table=table)
    c = compile_docx(path)
    t24 = [f for f in c.findings if f.code == "TPL024"]
    assert t24 and all(f.severity is Severity.ERROR for f in t24)


@pytest.mark.req("ENG-1")
def test_f4_supported_block_prefixes_are_not_tpl024():
    c = compile_text("{%p if a %}", "x", "{%p endif %}", "{# note #}{{ b }}")
    assert "TPL024" not in codes(c)


# F8 / F2 --------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-3")
@pytest.mark.parametrize(
    "text,name",
    [
        ("{{ self }}", "self"),
        ("{% if self %}x{% endif %}", "self"),
        ("{{ cycler }}", "cycler"),
        ("{{ namespace }}", "namespace"),
        ("{{ super }}", "super"),
        ("{% for p in xs %}{{ p._secret }}{% endfor %}", "p._secret"),
        ("{% for self in xs %}{{ self.n }}{% endfor %}", "self"),
    ],
)
def test_f8_reserved_names_are_tpl023(text, name):
    c = compile_text(text)
    t23 = [f for f in c.findings if f.code == "TPL023"]
    assert [f.data["name"] for f in t23] == [name]
    assert "self" not in c.fields and "cycler" not in c.fields


@pytest.mark.req("ENG-1")
def test_f2_dict_method_names_are_ordinary_item_fields():
    c = compile_text(
        "{% for o in orders %}{{ o.items }} {{ o.values }} {{ o.keys }} "
        "{{ o.copy }} {{ o.get }}{% endfor %}"
    )
    assert list(c.fields["orders"].item_fields) == [
        "items",
        "values",
        "keys",
        "copy",
        "get",
    ]
    assert not [f for f in c.findings if f.code.startswith("TPL")]


# F5 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-3", "D6")
def test_f5_boolean_prefix_wins_when_printed():
    c = compile_text(
        "{% if has_guarantor %}CLAUSE{% endif %} Guarantor: {{ has_guarantor }}"
    )
    assert c.fields["has_guarantor"].type.value == "boolean"
    assert "TPL025" not in codes(c)


@pytest.mark.req("ENG-1", "ENG-3")
def test_f5_truth_tested_and_printed_text_warns():
    c = compile_text("{% if guarantor %}CLAUSE{% endif %} Guarantor: {{ guarantor }}")
    assert c.fields["guarantor"].type.value == "text"
    t25 = [f for f in c.findings if f.code == "TPL025"]
    assert [(f.data["name"], f.severity) for f in t25] == [
        ("guarantor", Severity.WARNING)
    ]


# F9 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-7")
def test_f9_ordered_comparison_takes_the_overlay_type():
    ov = overlay("fields:\n  completion: {type: date}\n  longstop: {type: date}\n")
    c = compile_text("{% if completion > longstop %}late{% endif %}", overlay=ov)
    assert "OVL004" not in codes(c)
    assert [c.fields[n].type.value for n in ("completion", "longstop")] == [
        "date",
        "date",
    ]
    # one side typed by the overlay is enough
    ov = overlay("fields:\n  completion: {type: date}\n")
    c = compile_text("{% if completion > longstop %}late{% endif %}", overlay=ov)
    assert "OVL004" not in codes(c)
    assert c.fields["longstop"].type.value == "date"


# F10 ------------------------------------------------------------------------


@pytest.mark.req("ENG-17", "ENG-1")
def test_f10_tr_loop_with_min_items_compiles():
    path = CORPUS / "probes" / "dprobes" / "d3_tr_tags" / "d3_tr_tags.docx"
    c = compile_docx(path)  # default: a required list has min_items 1
    assert c.fields["line_items"].min_items == 1
    assert "DOC008" not in codes(c)
    c = compile_docx(path, overlay("fields:\n  line_items: {min_items: 1}\n"))
    assert "DOC008" not in codes(c)
    # a list that may be empty keeps the error
    c = compile_docx(path, overlay("fields:\n  line_items: {min_items: 0}\n"))
    assert "DOC008" in codes(c)
    c = compile_docx(path, overlay("fields:\n  line_items: {required: false}\n"))
    assert c.fields["line_items"].min_items == 0 and "DOC008" in codes(c)


@pytest.mark.req("ENG-17")
def test_f10_tr_if_keeps_doc008():
    c = compile_docx(
        CORPUS / "word_engineering" / "structural_corruption" / "p5d_src.docx"
    )
    assert "DOC008" in codes(c)


@pytest.mark.req("ENG-17", "ENG-1")
def test_f10_p_loop_alone_in_a_cell(tmp_path):
    path = F.make_docx(
        tmp_path / "t.docx",
        ["Intro"],
        cell_paragraphs=["{%p for i in xs %}", "{{ i.n }}", "{%p endfor %}"],
    )
    assert "DOC007" not in codes(compile_docx(path))
    path = F.make_docx(
        tmp_path / "u.docx",
        ["Intro"],
        cell_paragraphs=["{%p if a %}", "x", "{%p endif %}"],
    )
    assert "DOC007" in codes(compile_docx(path))


# F11 ------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-10")
def test_f11_join_and_length_imply_a_list():
    c = compile_text("{{ people|join(', ', ' and ', 'name') }}")
    spec = c.fields["people"]
    assert spec.type.value == "list" and list(spec.item_fields) == ["name"]
    c = compile_text("{{ people|join(', ', attribute='name') }} ({{ people|length }})")
    assert c.fields["people"].type.value == "list"
    assert list(c.fields["people"].item_fields) == ["name"]
    assert compile_text("{{ xs|length }}").fields["xs"].type.value == "list"


# F12 ------------------------------------------------------------------------


@pytest.mark.req("ENG-4", "ENG-1")
def test_f12_optional_field_in_ordered_comparison_warns():
    ov = overlay("fields:\n  b_date: {required: false}\n")
    c = compile_text("{% if a_date > b_date %}x{% endif %}", overlay=ov)
    t26 = [f for f in c.findings if f.code == "TPL026"]
    assert [(f.data["name"], f.severity) for f in t26] == [("b_date", Severity.WARNING)]
    assert "TPL026" not in codes(compile_text("{% if a_date > b_date %}x{% endif %}"))


# F3 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-2", "D4")
@pytest.mark.xfail(
    reason="waits for the adapter (C1) to unescape &amp; inside tag text", strict=False
)
def test_f3_ampersand_in_a_tested_literal(tmp_path):
    path = F.make_docx(tmp_path / "t.docx", ["{% if dept == 'R&D' %}x{% endif %}"])
    c = compile_docx(path)
    assert [ch.key for ch in c.fields["dept"].choices if ch.tested_at] == ["R&D"]
