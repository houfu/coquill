"""ENG-2 compile side: unknown functions and filters are errors; a branch
testing a value missing from the declared choices is an error (TPL013); a
declared choice no branch tests is a note (TPL014). Acceptance: issue #16's
repro yields one conditional, one loop and one error."""

from __future__ import annotations

from pathlib import Path

import a2_fakes as F
import pytest

from coquill_engine.schema.common import Severity
from coquill_engine.schema.overlay import Overlay, OverlayChoice, OverlayField
from coquill_engine.template.compiler import compile_source

CORPUS = Path(__file__).resolve().parents[2] / "corpus"

ISSUE16 = [
    "{%p if jurisdiction_type == “siac” %}",
    "... SIAC clause ...",
    "{%p endif %}",
    "{%p for party in parties_list %}",
    "{{ party.name }}, incorporated in {{ party.place_of_incorporation }}",
    "{%p endfor %}",
    "This Agreement is governed by {{ country_name(governing_law) }}.",
]


def _check_issue16(compiled, call_paragraph: int) -> None:
    import yaml  # vendored

    expected = yaml.safe_load(
        (CORPUS / "issue16" / "expected.yaml").read_text(encoding="utf-8")
    )["issue16_repro.docx"]
    conds = [n for n in compiled.tree if n.kind == "if"]
    loops = [n for n in compiled.tree if n.kind == "for"]
    errors = [f for f in compiled.findings if f.severity is Severity.ERROR]
    assert len(conds) == 1 and len(loops) == 1 and len(errors) == 1
    gate = expected["conditionals"][0]
    assert conds[0].branches[0].test.src == (
        f"{gate['gate_variable']} == '{gate['gate_value']}'"
    )
    spec = compiled.fields[gate["gate_variable"]]
    assert [c.key for c in spec.choices] == [gate["gate_value"], "other"]
    lp = expected["loops"][0]
    assert loops[0].target == lp["loop_var"] and loops[0].iter == lp["collection"]
    assert list(compiled.fields[lp["collection"]].item_fields) == lp["sub_variables"]
    # must_not_appear: no flat party.name / party.place_of_incorporation
    assert not any("." in n for n in compiled.fields)
    # warnings: undefined callable country_name -> an error in v4
    assert errors[0].code == "TPL005"
    assert errors[0].data["name"] == "country_name"
    assert errors[0].location.paragraph == call_paragraph
    assert (conds[0].block, loops[0].block) == ("p", "p")


@pytest.mark.req("ENG-2", "ENG-1", "D7")
def test_issue16_repro_fake_reader():
    compiled = compile_source(
        F.body(*ISSUE16), None, pack_name="i16", overlay_sha256=None
    )
    _check_issue16(compiled, call_paragraph=6)


@pytest.mark.req("ENG-2", "ENG-1", "D7")
def test_issue16_repro_real_word_file():
    from coquill_engine.errors import DependencyMissing
    from coquill_engine import word

    try:
        source = word.reader_for()(CORPUS / "issue16" / "issue16_repro.docx")
    except DependencyMissing:  # pragma: no cover - lxml absent
        pytest.skip("Word reader not available")
    compiled = compile_source(source, None, pack_name="i16", overlay_sha256=None)
    _check_issue16(compiled, call_paragraph=6)


@pytest.mark.req("ENG-2")
def test_unknown_filter_is_an_error():
    c = compile_source(
        F.body("{{ fee|currency }}"), None, pack_name="p", overlay_sha256=None
    )
    errs = [f for f in c.findings if f.severity is Severity.ERROR]
    assert [(f.code, f.data["name"]) for f in errs] == [("TPL006", "currency")]
    assert "money" in errs[0].fix  # the fix names the allowed filters


# The v3 consulting-agreement example: the overlay declares `cheque`, the
# template tests `check` (ENG-2 acceptance, second half).
CHEQUE_TEMPLATE = [
    "{%p if payment_method == 'bank_transfer' %}",
    "Bank details: {{ bank_name }}",
    "{%p elif payment_method == 'check' %}",
    "Cheques payable to {{ payee_name }}",
    "{%p endif %}",
]


def cheque_overlay() -> Overlay:
    return Overlay(
        fields={
            "payment_method": OverlayField(
                choices={
                    "bank_transfer": OverlayChoice(label="Bank transfer"),
                    "cheque": OverlayChoice(label="Cheque"),
                }
            )
        }
    )


@pytest.mark.req("ENG-2")
def test_cheque_check_is_flagged():
    c = compile_source(
        F.body(*CHEQUE_TEMPLATE), cheque_overlay(), pack_name="ca", overlay_sha256="x"
    )
    tpl = [
        (f.code, f.severity, f.data.get("value"))
        for f in c.findings
        if f.code in ("TPL013", "TPL014")
    ]
    assert tpl == [
        ("TPL013", Severity.ERROR, "check"),
        ("TPL014", Severity.NOTE, "cheque"),
    ]
    t013 = next(f for f in c.findings if f.code == "TPL013")
    assert t013.location.paragraph == 2
    assert "cheque" in t013.message and "check" in t013.message
    # a choice field accepts only declared keys: derived + overlay (merge)
    keys = {ch.key: ch.derived for ch in c.fields["payment_method"].choices}
    assert keys["cheque"] is False and keys["check"] is True


@pytest.mark.req("ENG-2")
def test_matching_overlay_is_clean_and_other_key_rules():
    tmpl = (
        CHEQUE_TEMPLATE[:3]
        + ["{%p elif payment_method == 'cheque' %}"]
        + CHEQUE_TEMPLATE[3:]
    )
    tmpl = tmpl[:-1] + ["{%p else %}", "Other: {{ other_terms }}", "{%p endif %}"]
    # no overlay: the else gets an automatic `other` key
    c = compile_source(F.body(*tmpl), None, pack_name="ca", overlay_sha256=None)
    pm = c.fields["payment_method"]
    assert pm.open_choice
    assert [ch.key for ch in pm.choices] == [
        "bank_transfer",
        "check",
        "cheque",
        "other",
    ]
    # overlay declares every tested key plus one more: that one reaches the
    # else, so no `other`; the extra key is TPL014 (note), never an error
    ov = cheque_overlay()
    ov.fields["payment_method"].choices["check"] = OverlayChoice(label="Check")
    ov.fields["payment_method"].choices["paynow"] = OverlayChoice(label="PayNow")
    c = compile_source(F.body(*tmpl), ov, pack_name="ca", overlay_sha256="x")
    codes = [
        (f.code, f.data.get("value")) for f in c.findings if f.code.startswith("TPL01")
    ]
    assert codes == [("TPL014", "paynow")]
    assert "other" not in [ch.key for ch in c.fields["payment_method"].choices]


@pytest.mark.req("ENG-2")
def test_every_untested_or_undeclared_key_is_reported():
    ov = cheque_overlay()
    ov.fields["payment_method"].choices["paynow"] = OverlayChoice(label="PayNow")
    tmpl = ["{%p if payment_method in ['check', 'cash'] %}", "x", "{%p endif %}"]
    c = compile_source(F.body(*tmpl), ov, pack_name="ca", overlay_sha256="x")
    got = sorted(
        (f.code, f.data["value"]) for f in c.findings if f.code.startswith("TPL01")
    )
    assert got == [
        ("TPL013", "cash"),
        ("TPL013", "check"),
        ("TPL014", "bank_transfer"),
        ("TPL014", "cheque"),
        ("TPL014", "paynow"),
    ]


def _choices(c, name="t"):
    spec = c.fields[name]
    return [
        (ch.key, ch.derived, bool(ch.tested_at)) for ch in spec.choices
    ], spec.open_choice


@pytest.mark.req("ENG-2", "ENG-1")
def test_implicit_else_gets_other_key():
    # lone if: the clause may simply be left out, so `other` is answerable
    c = compile_source(
        F.body("{% if t == 'a' %}x{% endif %}"),
        None,
        pack_name="p",
        overlay_sha256=None,
    )
    assert _choices(c) == ([("a", True, True), ("other", True, False)], False)
    # if/elif with no else, `in` included
    c = compile_source(
        F.body("{% if t == 'a' %}x{% elif t in ['b', 'c'] %}y{% endif %}"),
        None,
        pack_name="p",
        overlay_sha256=None,
    )
    assert [k for k, *_ in _choices(c)[0]] == ["a", "b", "c", "other"]
    assert _choices(c)[1] is False  # open_choice still means an explicit else
    # explicit else: open_choice and `other`, as before
    c = compile_source(
        F.body("{% if t == 'a' %}x{% else %}y{% endif %}"),
        None,
        pack_name="p",
        overlay_sha256=None,
    )
    assert _choices(c) == ([("a", True, True), ("other", True, False)], True)


@pytest.mark.req("ENG-2")
def test_overlay_declared_choices_get_no_automatic_key():
    # if/elif without else, overlay declares the set: no `other`; TPL013/014 unchanged
    c = compile_source(
        F.body(*CHEQUE_TEMPLATE), cheque_overlay(), pack_name="ca", overlay_sha256="x"
    )
    keys = [ch.key for ch in c.fields["payment_method"].choices]
    assert "other" not in keys
    assert sorted(
        (f.code, f.data["value"]) for f in c.findings if f.code in ("TPL013", "TPL014")
    ) == [
        ("TPL013", "check"),
        ("TPL014", "cheque"),
    ]
    # lone if, overlay declares exactly the tested key: still no `other`
    ov = Overlay(fields={"t": OverlayField(choices={"a": OverlayChoice(label="A")})})
    c = compile_source(
        F.body("{% if t == 'a' %}x{% endif %}"), ov, pack_name="p", overlay_sha256="x"
    )
    assert [ch.key for ch in c.fields["t"].choices] == ["a"]
    assert not [f for f in c.findings if f.code in ("TPL013", "TPL014")]


@pytest.mark.req("ENG-10", "ENG-7")
def test_computed_value_printed_by_name_is_not_a_field():
    from coquill_engine.template.overlay import parse_overlay

    ov, _ = parse_overlay(
        'coquill: "3"\ncomputed:\n  gst: {expr: "fee * 0.09", type: money}\n'
        "fields:\n  fee: {type: money, currency: SGD}\n"
    )
    c = compile_source(
        F.body("Fee {{ fee }} GST {{ gst }}"), ov, pack_name="p", overlay_sha256="x"
    )
    assert list(c.fields) == ["fee"] and c.order == ["fee"]
    assert list(c.computed) == ["gst"]
    assert not [f for f in c.findings if f.code in ("OVL002", "OVL009")]
    # declared as a field too: still a field, and OVL009
    ov, _ = parse_overlay(
        'coquill: "3"\ncomputed:\n  gst: "fee"\nfields:\n  gst: {label: GST}\n'
    )
    c = compile_source(
        F.body("{{ fee }} {{ gst }}"), ov, pack_name="p", overlay_sha256="x"
    )
    assert "gst" in c.fields
    assert "OVL009" in [f.code for f in c.findings]
