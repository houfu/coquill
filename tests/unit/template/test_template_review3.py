"""DESIGN §23 (third code review), A2's half: RB2, RB3, RB6, RB7, RB8, RB10."""

from __future__ import annotations

import a2_fakes as F
import pytest

from coquill_engine.schema.common import Severity
from coquill_engine.template.compiler import compile_source


def compile_text(*paragraphs, overlay=None):
    return compile_source(
        F.body(*paragraphs),
        overlay,
        pack_name="t",
        overlay_sha256="x" if overlay else None,
    )


def overlay(text: str):
    from coquill_engine.template.overlay import parse_overlay

    ov, findings = parse_overlay('coquill: "3"\n' + text)
    assert not [f for f in findings if f.severity is Severity.ERROR], findings
    return ov


def codes(c) -> list[str]:
    return [f.code for f in c.findings]


def of(c, code):
    return [
        (f.data.get("name"), f.data.get("field")) for f in c.findings if f.code == code
    ]


# RB2 ------------------------------------------------------------------------


@pytest.mark.req("ENG-10")
def test_rb2_untyped_operands_of_plus_are_ovl017():
    c = compile_text(
        "{{ alpha }} {{ beta }} {{ total }}",
        overlay=overlay('computed:\n  total: "alpha + beta"\n'),
    )
    assert sorted(of(c, "OVL017")) == [("total", "alpha"), ("total", "beta")]
    # an operand the overlay types as text is the same error
    c = compile_text(
        "{{ alpha }} {{ beta }} {{ total }}",
        overlay=overlay(
            "fields:\n  alpha: {type: text}\n  beta: {type: number}\n"
            'computed:\n  total: "alpha + beta"\n'
        ),
    )
    assert ("total", "alpha") in of(c, "OVL017")


@pytest.mark.req("ENG-10")
def test_rb2_accept_side():
    c = compile_text(
        "{{ alpha }} {{ beta }} {{ total }}",
        overlay=overlay(
            "fields:\n  alpha: {type: number}\n  beta: {type: money}\n"
            'computed:\n  total: "alpha + beta"\n'
        ),
    )
    assert "OVL017" not in codes(c)
    c = compile_text(
        "{{ first }} {{ last }} {{ full }}",
        overlay=overlay("computed:\n  full: \"first + ' ' + last\"\n"),
    )
    assert "OVL017" not in codes(c)
    # a sum nested under * is numeric: a clean numeric expression
    c = compile_text(
        "{{ base_fee }} {{ disbursements }} {{ total }}",
        overlay=overlay('computed:\n  total: "(base_fee + disbursements) * 1.09"\n'),
    )
    assert "OVL017" not in codes(c)
    assert [c.fields[n].type.value for n in ("base_fee", "disbursements")] == [
        "number",
        "number",
    ]


@pytest.mark.req("ENG-10")
def test_rb2_computed_over_an_optional_or_conditional_field_warns_ovl018():
    ov = overlay(
        "fields:\n  fee: {type: money}\n  extra: {type: money, required: false}\n"
        "  bonus: {type: money}\n"
        'computed:\n  total: "fee + extra + bonus"\n'
    )
    c = compile_text(
        "{{ fee }} {{ extra }} {{ total }}",
        "{% if paid %}{{ bonus }}{% endif %}",
        overlay=ov,
    )
    got = [(n, f) for n, f in of(c, "OVL018")]
    assert sorted(got) == [("total", "bonus"), ("total", "extra")]
    assert all(f.severity is Severity.WARNING for f in c.findings if f.code == "OVL018")


# RB3 ------------------------------------------------------------------------


@pytest.mark.req("ENG-10", "ENG-2")
def test_rb3_every_filter_declares_a_result_class():
    from coquill_engine.values.filters import FILTERS, RESULT_CLASS

    assert set(RESULT_CLASS) == set(FILTERS)
    assert set(RESULT_CLASS.values()) <= {"text", "number", "list", "same"}


ARGS = {"date": "('yyyy')", "plural": "('a', 'b')", "join": "(', ', attribute='n')"}


@pytest.mark.req("ENG-10", "ENG-2")
@pytest.mark.parametrize("literal", ["2026", "'2026'", "true"])
def test_rb3_every_filter_against_every_literal_kind(literal):
    from coquill_engine.values.filters import FILTERS, RESULT_CLASS

    for name in sorted(FILTERS):
        side = f"x|{name}{ARGS.get(name, '')}"
        c = compile_text(f"{{% if {side} == {literal} %}}y{{% endif %}}")
        cls = RESULT_CLASS[name]
        bad = (cls == "number" and literal != "2026") or (
            cls == "text" and literal == "2026"
        )
        assert ("TPL027" in codes(c)) is bad, (side, literal)


@pytest.mark.req("ENG-10", "ENG-2")
def test_rb3_reviewers_cases():
    for text in (
        "{% if signing_date|date('yyyy') == 2026 %}x{% endif %}",
        "{% if signing_date|iso == 2026 %}x{% endif %}",
        "{% if qty|ordinal == 3 %}x{% endif %}",
        "{% if fee|money == 5 %}x{% endif %}",
    ):
        assert "TPL027" in codes(compile_text(text)), text
    for text in (
        "{% if signing_date|date('yyyy') == '2026' %}x{% endif %}",
        "{% if qty|ordinal == '3rd' %}x{% endif %}",
    ):
        assert "TPL027" not in codes(compile_text(text)), text


# RB6 ------------------------------------------------------------------------

PLAN = overlay(
    "fields:\n  plan:\n    choices:\n      gold: {label: Gold}\n      silver: {label: Silver}\n"
    "  previous_plan:\n    choices:\n      gold: {label: Gold}\n      silver: {label: Silver}\n"
)


def plan_body(literal):
    return [
        "Plan {{ plan }} was {{ previous_plan }}",
        "{%p if plan == previous_plan %}",
        "Unchanged.",
        "{%p endif %}",
        f"{{%p if plan == '{literal}' %}}",
        "Perks.",
        "{%p endif %}",
    ]


@pytest.mark.req("ENG-2")
def test_rb6_typo_beside_a_field_comparison_is_tpl013():
    c = compile_source(
        F.body(*plan_body("glod")), PLAN, pack_name="t", overlay_sha256="x"
    )
    t13 = [f.data["value"] for f in c.findings if f.code == "TPL013"]
    assert t13 == ["glod"]


@pytest.mark.req("ENG-2")
def test_rb6_tested_choice_is_not_untested():
    c = compile_source(
        F.body(*plan_body("gold")), PLAN, pack_name="t", overlay_sha256="x"
    )
    assert "TPL013" not in codes(c)
    untested = [
        (f.data["name"], f.data["value"]) for f in c.findings if f.code == "TPL014"
    ]
    assert ("plan", "gold") not in untested and (
        "previous_plan",
        "gold",
    ) not in untested
    assert ("plan", "silver") in untested


# RB7 ------------------------------------------------------------------------


@pytest.mark.req("ENG-1")
def test_rb7_three_way_clash_reports_a_pair_and_never_raises():
    c = compile_text(
        "{% if qty > 5 %}a{% endif %}",
        "{% if qty == fee_amount %}b{% endif %}",
        "{% if qty == count %}c{% endif %}",
        overlay=overlay("fields:\n  count: {type: number}\n"),
    )
    t27 = [f for f in c.findings if f.code == "TPL027"]
    assert len(t27) == 1
    assert {t27[0].data["left_type"], t27[0].data["right_type"]} == {"number", "money"}


# RB8 ------------------------------------------------------------------------


@pytest.mark.req("ENG-1")
def test_rb8_empty_string_is_a_truth_test():
    c = compile_text("{% if notes != '' %}Notes: {{ notes }}{% endif %}")
    assert c.fields["notes"].type.value == "text" and c.fields["notes"].choices == []
    c = compile_text("{% if notes == '' %}none{% endif %}")
    assert c.fields["notes"].choices == []
    c = compile_text("{% if t in ['', 'a'] %}x{% endif %}")
    assert [ch.key for ch in c.fields["t"].choices] == ["a", "other"]


# RB10 -----------------------------------------------------------------------


@pytest.mark.req("GEN-15", "ENG-10")
def test_rb10_inputs_to_a_computed_gate_are_gates():
    ov = overlay(
        "fields:\n  fee: {type: money}\n  qty: {type: number}\n"
        'computed:\n  base: "fee * qty"\n  total: "base + 10"\n'
    )
    c = compile_text(
        "{{ fee }} {{ qty }}",
        "{%p if total > 100 %}",
        "{{ approver }}",
        "{%p endif %}",
        overlay=ov,
    )
    assert c.fields["fee"].gates == ["approver"]
    assert c.fields["qty"].gates == ["approver"]
    # accept side: a field no condition reads is not a gate
    assert c.fields["approver"].gates == []


# DESIGN §24 -----------------------------------------------------------------


@pytest.mark.req("ENG-1")
@pytest.mark.parametrize(
    "text",
    [
        "{% if special_terms != '' %}Terms: {{ special_terms }}{% endif %}",
        "{% if special_terms != '' %}Special terms apply.{% endif %}",
        "{% if special_terms == '' %}None.{% endif %}",
    ],
)
def test_rc1_empty_string_comparison_keeps_text(text):
    c = compile_text(text)
    spec = c.fields["special_terms"]
    assert spec.type.value == "text" and spec.choices == []


@pytest.mark.req("ENG-1")
def test_rc1_empty_string_does_not_override_another_type():
    c = compile_text("{% if start_date != '' %}x{% endif %}")
    assert c.fields["start_date"].type.value == "date"
    assert "TPL027" not in codes(c)


@pytest.mark.req("ENG-4")
def test_rc2_no_tpl026_for_empty_string_but_kept_for_others():
    ov = overlay("fields:\n  notes: {required: false}\n")
    c = compile_text(
        "{% if notes == '' %} No notes.{% else %} Notes: {{ notes }}{% endif %}",
        overlay=ov,
    )
    assert "TPL026" not in codes(c)
    c = compile_text(
        "{% if notes == 'none' %}x{% endif %}{{ notes }}",
        overlay=ov,
    )
    assert "TPL026" in codes(c)


@pytest.mark.req("ENG-1", "ENG-2")
def test_rc7_filter_result_against_a_field_of_another_class():
    ov = overlay("fields:\n  year: {type: number}\n")
    c = compile_text(
        "{%p if signing_date|date('yyyy') == year %}", "x", "{%p endif %}", overlay=ov
    )
    assert "TPL027" in codes(c)
    # number term against a field the overlay types as text
    ov = overlay("fields:\n  label: {type: text}\n")
    c = compile_text("{% if parties|length == label %}x{% endif %}", overlay=ov)
    assert "TPL027" in codes(c)


@pytest.mark.req("ENG-1")
def test_rc7_accept_untyped_field_unifies_to_text():
    c = compile_text("{%p if signing_date|date('yyyy') == year %}", "x", "{%p endif %}")
    assert c.fields["year"].type.value == "text"
    assert "TPL027" not in codes(c)
    c = compile_text("{% if parties|length == n %}x{% endif %}")
    assert c.fields["n"].type.value == "number" and "TPL027" not in codes(c)


# DESIGN §25 -----------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize(
    "paragraphs,ov",
    [
        (
            [
                "{% if tier == 'gold' %}GOLD{% else %}OTHER{% endif %}",
                "{% if tier != '' %}Tier: {{ tier }}{% endif %}",
            ],
            None,
        ),
        (["{% if tier == 'gold' %}GOLD{% elif tier == '' %}NONE{% endif %}"], None),
        (["{% if tier in ['', 'gold'] %}G{% endif %}"], None),
        (
            ["{% if tier == 'gold' %}GOLD{% else %}OTHER{% endif %}"],
            "rules:\n  - {id: r, check: \"tier != ''\", message: m}\n",
        ),
    ],
)
def test_rd1_empty_string_does_not_stop_a_choice(paragraphs, ov):
    c = compile_text(*paragraphs, overlay=overlay(ov) if ov else None)
    spec = c.fields["tier"]
    assert spec.type.value == "choice"
    assert [ch.key for ch in spec.choices] == ["gold", "other"]


@pytest.mark.req("ENG-1")
@pytest.mark.parametrize(
    "text",
    [
        "{% if tier %}x{% endif %}{% if tier != '' %}y{% endif %}",
        "{% if tier != '' %}y{% endif %}",
        "{% if tier in [''] %}y{% endif %}",
    ],
)
def test_rd1_empty_string_with_a_truth_test_or_alone_is_text(text):
    c = compile_text(text)
    assert c.fields["tier"].type.value == "text"
    assert c.fields["tier"].choices == []


@pytest.mark.req("ENG-1", "ENG-2")
def test_rd3_iso_against_a_date_field_is_allowed():
    c = compile_text("{% if start_date|iso == end_date %}SAME{% endif %}")
    assert "TPL027" not in codes(c)
    assert c.fields["end_date"].type.value == "date"
    c = compile_text("{% if start_date|iso == '2026-01-02' %}x{% endif %}")
    assert "TPL027" not in codes(c)
    # other text-class results against a non-text field stay TPL027
    ov = overlay("fields:\n  year: {type: number}\n")
    c = compile_text(
        "{% if signing_date|date('yyyy') == year %}x{% endif %}", overlay=ov
    )
    assert "TPL027" in codes(c)
    c = compile_text("{% if start_date|date('yyyy') == end_date %}x{% endif %}")
    assert "TPL027" in codes(c)
