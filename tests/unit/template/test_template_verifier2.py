"""Regression tests for the verifier's second pass (N1, N3, N4, F12), A2's half.

Each test reproduces the verifier's case; each failed before the fix."""

from __future__ import annotations

import a2_fakes as F
import pytest

from coquill_engine.schema.common import Severity
from coquill_engine.template.compiler import compile_source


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


def types(c, *names) -> list[str]:
    return [c.fields[n].type.value for n in names]


# N1 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-2")
def test_n1_equality_between_fields_unifies_types():
    c = compile_text(
        "{% if paid_amount == invoice_total %}PAID IN FULL{% else %}BALANCE DUE{% endif %}"
    )
    assert types(c, "paid_amount", "invoice_total") == ["money", "money"]
    c = compile_text("{% if signing_date == start %}same{% else %}different{% endif %}")
    assert types(c, "signing_date", "start") == ["date", "date"]
    # overlay wins for the untyped side
    c = compile_text(
        "{% if a != b %}x{% endif %}", overlay=overlay("fields:\n  b: {type: number}\n")
    )
    assert types(c, "a", "b") == ["number", "number"]
    # neither typed: both stay text
    assert types(compile_text("{% if a == b %}x{% endif %}"), "a", "b") == [
        "text",
        "text",
    ]


@pytest.mark.req("ENG-1", "ENG-2")
def test_n1_both_typed_and_different_is_tpl027():
    c = compile_text("{% if start_date == fee_amount %}x{% endif %}")
    t27 = [f for f in c.findings if f.code == "TPL027"]
    assert [(f.severity, f.data["left_type"], f.data["right_type"]) for f in t27] == [
        (Severity.ERROR, "date", "money")
    ]


# N3 -------------------------------------------------------------------------


@pytest.mark.req("ENG-1", "ENG-2", "ENG-7")
def test_n3a_overlay_money_against_number_is_tpl027():
    ov = overlay("fields:\n  fee: {type: money}\n  limit: {type: number}\n")
    c = compile_text("{% if fee > limit %}x{% endif %}", overlay=ov)
    assert "TPL027" in codes(c)


@pytest.mark.req("ENG-1")
def test_n3b_ordered_comparison_with_a_string_is_never_a_choice():
    c = compile_text("{% if start_date >= '2026-06-01' %}x{% endif %}")
    spec = c.fields["start_date"]
    assert spec.type.value == "date" and spec.choices == []
    assert not [f for f in c.findings if f.severity is Severity.ERROR]
    # an untyped field compared with an ISO date becomes a date
    assert types(
        compile_text("{% if start > '2026-06-01' %}x{% endif %}"), "start"
    ) == ["date"]
    # not an ISO date, or a number-typed field with a quoted number: TPL027
    for text in (
        "{% if start_date >= '1 June 2026' %}x{% endif %}",
        "{% if count > '5' %}x{% endif %}{% if count == 2 %}y{% endif %}",
        "{% if fee_amount > '100' %}x{% endif %}",
    ):
        assert "TPL027" in codes(compile_text(text)), text


@pytest.mark.req("ENG-1", "ENG-10")
def test_n3c_join_without_an_item_field_is_a_lint_error():
    c = compile_text("{{ xs|join(', ') }}")
    t15 = [f for f in c.findings if f.code == "TPL015"]
    assert len(t15) == 1 and "item field" in t15[0].message
    assert "TPL015" not in codes(compile_text("{{ xs|join(', ', attribute='n') }}"))


# N4 -------------------------------------------------------------------------

PRINTABLE = [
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


@pytest.mark.req("ENG-1", "ENG-3")
@pytest.mark.parametrize("name", PRINTABLE)
def test_n4a_names_that_print_are_ordinary_fields(name):
    c = compile_text(f"{{{{ {name} }}}}")
    assert list(c.fields) == [name] and "TPL023" not in codes(c)


@pytest.mark.req("ENG-1", "ENG-3")
def test_n4a_reserved_list_matches_a_probe_of_the_sandbox():
    from jinja2.defaults import DEFAULT_NAMESPACE

    from coquill_engine.expr.environment import make_environment
    from coquill_engine.expr.model import reserved_names

    env = make_environment()
    broken = set()
    for name in sorted(set(DEFAULT_NAMESPACE) | {"self", *PRINTABLE}):
        for src in ("{{ %s }}", "{%% if %s == 'A' %%}A{%% endif %%}"):
            try:
                out = env.from_string(src % name).render(**{name: "A"})
            except Exception:  # noqa: BLE001 - any failure means "breaks"
                out = None
            if out != "A":
                broken.add(name)
    assert broken == set(reserved_names()) == {"self"}


@pytest.mark.req("ENG-1")
def test_n4b_length_on_a_text_field_is_its_character_count():
    c = compile_text("{{ notes }} ({{ notes|length }} chars)")
    assert types(c, "notes") == ["text"] and "TPL012" not in codes(c)
    c = compile_text(
        "{{ notes|length }}", overlay=overlay("fields:\n  notes: {type: text}\n")
    )
    assert types(c, "notes") == ["text"] and "OVL004" not in codes(c)
    # |length claims no type (§4.3a); iterating makes the list
    assert types(compile_text("{{ xs|length }}"), "xs") == ["text"]
    assert types(
        compile_text("{{ xs|length }}{% for x in xs %}{{ x.n }}{% endfor %}"), "xs"
    ) == ["list"]


# F12 ------------------------------------------------------------------------


@pytest.mark.req("ENG-4", "ENG-1")
@pytest.mark.parametrize(
    "text",
    [
        "{% if b_date == a_date %}x{% endif %}",
        "{% if b_date != a_date %}x{% endif %}",
        "{% if seat == 'siac' %}x{% endif %}{% if b_date %}{% endif %}",
        "{% if b_date in ['2026-01-01'] %}x{% endif %}",
    ],
)
def test_f12_optional_field_in_equality_or_in_warns(text):
    name = "seat" if "seat" in text else "b_date"
    ov = overlay(f"fields:\n  {name}: {{required: false}}\n")
    c = compile_text(text, overlay=ov)
    assert [f.data["name"] for f in c.findings if f.code == "TPL026"] == [name]
