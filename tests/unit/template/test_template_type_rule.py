"""DESIGN §4.3a, the type rule: one algorithm over the whole pack (classes of
compared fields, three tiers of claims), independent of clause order."""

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


def types(c, *names) -> list[str]:
    out = []
    for n in names:
        if "." in n:
            lst, attr = n.split(".")
            out.append(c.fields[lst].item_fields[attr].type.value)
        else:
            out.append(c.fields[n].type.value)
    return out


def errors(c) -> list[str]:
    return sorted(f.code for f in c.findings if f.severity is Severity.ERROR)


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize("reverse", [False, True])
def test_chain_of_comparisons_is_one_class_in_any_order(reverse):
    clauses = [
        "{% if delivery == completion %}SAME{% else %}DIFF{% endif %}",
        "{% if completion == signing_date %}A{% endif %}",
    ]
    c = compile_text(*(reversed(clauses) if reverse else clauses))
    assert types(c, "delivery", "completion", "signing_date") == ["date"] * 3
    assert errors(c) == []


@pytest.mark.req("ENG-1")
def test_item_fields_are_nodes():
    c = compile_text(
        "{% for m in milestones %}"
        "{% if m.due_date == completion %}due{% endif %}"
        "{% if m.start_date == m.finish %}same day{% endif %}"
        "{% endfor %}"
    )
    assert types(c, "completion", "milestones.due_date") == ["date", "date"]
    assert types(c, "milestones.finish") == ["date"]


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize("declared", [False, True])
def test_date_and_money_in_one_class_is_tpl027(declared):
    ov = overlay("fields:\n  fee_amount: {type: money}\n") if declared else None
    c = compile_text(
        "{% if a == b %}1{% endif %}",
        "{% if b == c_date %}2{% endif %}",
        "{% if a == fee_amount %}3{% endif %}",
        overlay=ov,
    )
    t27 = [f for f in c.findings if f.code == "TPL027"]
    assert len(t27) == 1 and "OVL004" not in errors(c)
    named = t27[0].data["members"]
    for n in ("a", "b", "c_date", "fee_amount"):
        assert n in named
    assert c.fields["c_date"].type.value == "date"  # never silently money


@pytest.mark.req("ENG-1", "ENG-2", "ENG-4")
def test_rules_and_computed_values_join_the_graph():
    ov = overlay(
        "rules:\n"
        "  - {id: r1, check: end >= start_date, message: m1}\n"
        "  - {id: r2, check: qty <= 10, message: m2}\n"
        "  - {id: r3, check: milestones|length >= 1, message: m3}\n"
        "  - {id: r4, check: total_due < 100, message: m4}\n"
        "computed:\n"
        "  total_due: fee_amount + expenses_amount\n"
        "  pay: rate_amount * hours\n"
        "fields:\n  hours: {type: number}\n"
    )
    c = compile_text(
        "{{ end }} {{ start_date }} {{ qty }} {{ fee_amount }} {{ expenses_amount }}",
        "{{ rate_amount }} {{ hours }}",
        "{% for m in milestones %}{{ m.title }}{% endfor %}",
        overlay=ov,
    )
    assert types(c, "end", "qty", "hours", "rate_amount") == [
        "date",
        "number",
        "number",
        "money",
    ]
    assert c.computed["total_due"].type.value == "money"
    assert errors(c) == []


@pytest.mark.req("ENG-1")
def test_iso_literal_against_a_date_is_a_date_not_a_choice():
    c = compile_text("{% if start_date == '2026-01-02' %}x{% endif %}")
    assert types(c, "start_date") == ["date"] and c.fields["start_date"].choices == []
    assert errors(c) == []
    ov = overlay("fields:\n  start: {type: date}\n")
    c = compile_text("{% if start == '2026-01-02' %}x{% endif %}", overlay=ov)
    assert types(c, "start") == ["date"] and errors(c) == []
    # unclaimed with only == tests: a choice
    c = compile_text("{% if start == '2026-01-02' %}x{% endif %}")
    assert [ch.key for ch in c.fields["start"].choices] == ["2026-01-02", "other"]


@pytest.mark.req("ENG-1")
def test_email_and_text_unify():
    c = compile_text("{% if contact_email == billing_contact %}same{% endif %}")
    assert types(c, "contact_email", "billing_contact") == ["email", "email"]


@pytest.mark.req("ENG-1")
def test_numeric_claims():
    c = compile_text(
        "{% if fee_amount > 10000 %}big{% endif %}",
        "{{ fee|money }} ({{ fee|in_words('money') }})",
        "{% if term_years == 1 %}one year{% endif %}",
        "{% if n in [1, 2] %}few{% endif %}",
    )
    assert types(c, "fee_amount", "fee", "term_years", "n") == [
        "money",
        "money",
        "number",
        "number",
    ]
    assert errors(c) == []


@pytest.mark.req("ENG-1")
def test_prefix_beats_suffix_and_step3():
    c = compile_text(
        "{% if has_end_date %}x{% endif %}{{ has_end_date }}",
        "{% if seat == 'icc' %}y{% endif %}",
        "{{ notes }}",
        "{% if flag %}z{% endif %}",
    )
    assert types(c, "has_end_date", "seat", "notes", "flag") == [
        "boolean",
        "choice",
        "text",
        "boolean",
    ]


@pytest.mark.req("ENG-1")
def test_accept_side_keeps_working():
    c = compile_text(
        "{{ range }} {{ dict }}",
        "{{ notes }} ({{ notes|length }} chars)",
        "{{ people|join(', ', ' and ', 'name') }}",
        "{% if start >= '2026-06-01' %}late{% endif %}",
        "{% if completion > longstop %}after{% endif %}",
        overlay=overlay(
            "fields:\n  completion: {type: date}\n  longstop: {type: date}\n"
        ),
    )
    assert types(c, "range", "dict", "notes", "people", "start", "longstop") == [
        "text",
        "text",
        "text",
        "list",
        "date",
        "date",
    ]
    assert errors(c) == []


@pytest.mark.req("ENG-17", "ENG-1")
def test_optional_header_row_with_required_row_loop_compiles(tmp_path):
    from coquill_engine.word import adapter

    if not adapter.available().can_read:  # pragma: no cover
        pytest.skip("Word reader not available")
    path = F.make_docx(
        tmp_path / "t.docx",
        ["Intro"],
        table=[
            ["{%tr if show_header %}"],
            ["Header"],
            ["{%tr endif %}"],
            ["{%tr for i in xs %}"],
            ["{{ i.n }}"],
            ["{%tr endfor %}"],
        ],
    )
    c = compile_source(F.read_docx(path), None, pack_name="t", overlay_sha256=None)
    assert errors(c) == []


# DESIGN §21 "Comparison sides" (RV4): every side has a class -----------------


@pytest.mark.req("ENG-1", "ENG-2")
@pytest.mark.parametrize(
    "text",
    [
        "{%p if parties|length == '1' %}",
        "{% for p in parties %}{% if loop.index == '1' %}x{% endif %}{% endfor %}",
        "{% if name|length in ['3', '4'] %}x{% endif %}",
        "{% if loop_n|length > '2' %}x{% endif %}",
        "{% if t|upper == 1 %}x{% endif %}",
        "{% if t|lower in ['a', 2] %}x{% endif %}",
        "{% if parties|length == true %}x{% endif %}",
    ],
)
def test_literal_of_the_wrong_class_against_a_term_is_tpl027(text):
    paragraphs = [text, "x", "{%p endif %}"] if text.startswith("{%p") else [text]
    c = compile_text(*paragraphs)
    assert "TPL027" in errors(c), text


@pytest.mark.req("ENG-1")
@pytest.mark.parametrize(
    "text",
    [
        "{% if parties|length == 1 %}one{% endif %}",
        "{% for p in parties %}{% if loop.index == 1 %}{{ p.n }}{% endif %}{% endfor %}",
        "{% if t|upper == 'R&D' %}x{% endif %}",
        "{% if notes|length > 0 %}{{ notes }}{% endif %}",
        "{% if t|title in ['A', 'B'] %}x{% endif %}",
        "{% if t|slug == 'x' %}x{% endif %}",  # unknown class: claims nothing
    ],
)
def test_literal_of_the_right_class_is_accepted(text):
    assert "TPL027" not in errors(compile_text(text)), text


# DESIGN §21 "Computed gates": OVL016 ----------------------------------------

GATED = [
    "Fee {{ fee }} x {{ qty }}",
    "{%p if total > 100 %}",
    "Surcharge {{ surcharge }} approved by {{ approver }}",
    "{%p endif %}",
]


@pytest.mark.req("ENG-10")
def test_computed_reading_a_field_behind_its_own_gate_is_ovl016():
    ov = overlay('computed:\n  total: "fee * qty + surcharge"\n')
    c = compile_text(*GATED, overlay=ov)
    o16 = [f for f in c.findings if f.code == "OVL016"]
    assert [(f.data["name"], f.data["field"], f.severity) for f in o16] == [
        ("total", "surcharge", Severity.ERROR)
    ]
    # through another computed value
    ov = overlay('computed:\n  base: "fee * qty + surcharge"\n  total: "base + 10"\n')
    c = compile_text(*GATED, overlay=ov)
    assert ("total", "surcharge") in [
        (f.data["name"], f.data["field"]) for f in c.findings if f.code == "OVL016"
    ]


@pytest.mark.req("ENG-10")
def test_computed_gate_accept_side():
    # gates a field it does not read
    ov = overlay('computed:\n  total: "fee * qty"\n')
    c = compile_text(*GATED, overlay=ov)
    assert "OVL016" not in [f.code for f in c.findings]
    # the field also appears outside the block: not behind the gate
    ov = overlay('computed:\n  total: "fee * qty + surcharge"\n')
    c = compile_text(*GATED, "Note {{ surcharge }}", overlay=ov)
    assert "OVL016" not in [f.code for f in c.findings]
