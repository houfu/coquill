"""WP-B: loading coquill.yaml (DESIGN.md §7.1, §8.6)."""

from __future__ import annotations

import pytest

from coquill_engine.schema.common import FieldType, Severity, Story, TemplateStatus
from coquill_engine.template.overlay import dump_overlay, load_overlay, parse_overlay

FULL = """\
coquill: 3
meta:
  display_name: Consulting Agreement
  description: "Client and individual consultant"
  aliases: [consultancy, contractor agreement]
  category: legal
  locale: en-SG
  version: 1.0.0
  status: ready
  approved: {by: "A. Reviewer", on: 2026-12-10, template_sha256: "9f2c"}
  provenance: {source: "firm form", licence: null, attribution: null, share_scope: firm}
naming: "consulting_{{ client_name|slug }}_{{ effective_date|iso }}"
review: required
fields:
  payment_method:
    label: Payment method
    ask: "How will the consultant be paid?"
    choices:
      bank_transfer: {label: Bank transfer, help: "Adds bank details at clause 4.1"}
      cheque: {label: Cheque}
    default: bank_transfer
    display: label
  effective_date: {type: date, format: "d MMMM yyyy", default: today}
  fee: {type: money, currency: SGD}
  notes: {type: text_block, required: false, may_stay_pending: true}
  milestones:
    label: Milestone
    min_items: 1
    max_items: 20
    fields:
      due_date: {type: date, format: "d MMMM yyyy"}
groups:
  - {id: parties, title: Parties, fields: [client_name, consultant_name]}
rules:
  - id: sign_after_start
    check: consultant_signature_date >= effective_date
    when: null
    message: "The consultant cannot sign before the agreement takes effect."
    severity: escalate
    fields: [consultant_signature_date, effective_date]
computed:
  milestone_count: "milestones|length"
  total_fee: {expr: "fee * 1.09", type: money}
hints:
  - {field: client_name, note: "Use the name on the ACRA record."}
scrub:
  keep: [custom:MatterType]
  remove: []
"""


def codes(findings):
    return [f.code for f in findings]


@pytest.mark.req("ENG-7")
def test_design_example_loads_without_findings(tmp_path):
    p = tmp_path / "coquill.yaml"
    p.write_text(FULL, encoding="utf-8")
    ov, findings = load_overlay(p)
    assert findings == []
    assert ov.coquill == 3
    assert ov.meta.status is TemplateStatus.READY
    assert ov.meta.aliases == ["consultancy", "contractor agreement"]
    assert ov.meta.provenance.share_scope == "firm"
    assert ov.meta.provenance.licence is None
    assert ov.review == "required"
    pm = ov.fields["payment_method"]
    assert list(pm.choices) == ["bank_transfer", "cheque"]
    assert pm.choices["bank_transfer"].help == "Adds bank details at clause 4.1"
    assert pm.default == "bank_transfer" and pm.display == "label"
    assert ov.fields["effective_date"].type is FieldType.DATE
    assert ov.fields["notes"].required is False
    assert ov.fields["notes"].may_stay_pending is True
    ms = ov.fields["milestones"]
    assert (ms.min_items, ms.max_items) == (1, 20)
    assert ms.fields["due_date"].type is FieldType.DATE
    assert ov.groups[0].fields == ["client_name", "consultant_name"]
    assert ov.computed["milestone_count"].expr == "milestones|length"
    assert ov.computed["total_fee"].type is FieldType.MONEY
    assert ov.hints[0].field == "client_name"
    assert ov.scrub.keep == ["custom:MatterType"]


@pytest.mark.req("ENG-2", "ENG-7")
def test_escalate_rule_severity_loads():
    ov, findings = parse_overlay(FULL)
    rule = ov.rules[0]
    assert rule.severity is Severity.ESCALATE
    assert rule.when is None
    assert rule.fields == ["consultant_signature_date", "effective_date"]


@pytest.mark.req("ENG-7", "D6")
def test_yaml_trap_choice_keys_yes_no_stay_strings():
    ov, findings = parse_overlay(
        "coquill: 3\nfields:\n  agreed:\n    choices:\n"
        "      yes: {label: Agreed}\n      no: {label: Not agreed}\n"
    )
    assert findings == []
    assert list(ov.fields["agreed"].choices) == ["yes", "no"]
    assert all(isinstance(k, str) for k in ov.fields["agreed"].choices)


@pytest.mark.req("ENG-7")
def test_yaml_trap_approved_on_stays_a_string():
    ov, findings = parse_overlay(
        "coquill: 3\nmeta:\n  status: ready\n"
        "  approved: {by: A. Reviewer, on: 2026-12-10, template_sha256: abc}\n"
    )
    assert findings == []
    assert ov.meta.approved.on == "2026-12-10"
    assert type(ov.meta.approved.on) is str


@pytest.mark.req("ENG-7", "D6")
def test_yaml_trap_default_no_on_text_stays_text():
    ov, findings = parse_overlay("coquill: 3\nfields:\n  country: {default: No}\n")
    assert findings == []
    assert ov.fields["country"].default == "No"


@pytest.mark.req("ENG-7")
def test_yaml_trap_numbers_stay_as_written():
    ov, _ = parse_overlay(
        "coquill: 3\nmeta: {version: 1.10}\nfields:\n  ref: {default: '012'}\n"
        "  time: {default: 12:30}\n"
    )
    assert ov.meta.version == "1.10"
    assert ov.fields["ref"].default == "012"
    assert ov.fields["time"].default == "12:30"


@pytest.mark.req("ENG-7")
def test_unknown_key_is_ovl001_naming_the_key_and_line():
    text = "coquill: 3\nfields:\n  fee:\n    type: money\n    lable: Fee\n"
    ov, findings = parse_overlay(text)
    assert codes(findings) == ["OVL001"]
    f = findings[0]
    assert f.severity is Severity.ERROR
    assert "`lable`" in f.message
    assert f.location.story is Story.OVERLAY
    assert f.location.line == 5
    assert ov.fields["fee"].type is FieldType.MONEY  # the rest still loads


@pytest.mark.req("ENG-7")
def test_unknown_top_level_key():
    _, findings = parse_overlay("coquill: 3\nquestions: {}\n")
    assert codes(findings) == ["OVL001"]
    assert "`questions`" in findings[0].message
    assert findings[0].location.line == 2


@pytest.mark.req("ENG-7")
@pytest.mark.parametrize(
    "text,key,line",
    [
        (
            "coquill: 3\nfields:\n  bank_name:\n    when: include_bank_details\n",
            "when",
            4,
        ),
        (
            "coquill: 3\nfields:\n  bank_name: {label: Bank, visible_if: x}\n",
            "visible_if",
            3,
        ),
        (
            "coquill: 3\ngroups:\n  - id: bank\n    title: Bank\n    condition: x\n",
            "condition",
            5,
        ),
        ("coquill: 3\nvariables:\n  a: {}\n", "variables", 2),
        (
            "coquill: 3\nfields:\n  milestones:\n    fields:\n      title: {depends_on: x}\n",
            "depends_on",
            5,
        ),
        ("coquill: 3\nfields:\n  pm:\n    choices:\n      a: {gate: x}\n", "gate", 5),
    ],
)
def test_overlay_restating_structure_is_ovl006(text, key, line):
    _, findings = parse_overlay(text)
    assert codes(findings) == ["OVL006"]
    assert findings[0].severity is Severity.ERROR
    assert key in findings[0].message
    assert findings[0].location.line == line


@pytest.mark.req("ENG-7")
def test_rule_when_is_not_structure():
    _, findings = parse_overlay(
        "coquill: 3\nrules:\n  - {id: r, check: a, message: m, when: b}\n"
    )
    assert findings == []


@pytest.mark.req("ENG-7", "ENG-11")
def test_v2_config_shape_is_flagged_not_silently_read():
    """A v2 config.yaml renamed to coquill.yaml restates structure (groups with
    condition/loop, top-level variables) and lacks the schema line."""
    text = (
        "meta:\n  display_name: X\nvariables:\n  a: {label: A}\n"
        "groups:\n  - name: Bank\n    condition: include_bank_details\n"
        "    variables: [a]\n"
    )
    _, findings = parse_overlay(text)
    got = codes(findings)
    assert got.count("OVL006") == 3  # variables (top), condition, variables (group)
    assert "OVL001" in got  # coquill missing; group `name` unknown


@pytest.mark.req("ENG-7")
@pytest.mark.parametrize("value", ["2", "4"])
def test_other_schema_version_is_ovl012(value):
    ov, findings = parse_overlay(f"coquill: {value}\n")
    assert codes(findings) == ["OVL012"]
    assert findings[0].severity is Severity.WARNING
    assert value in findings[0].message


@pytest.mark.req("ENG-7")
@pytest.mark.parametrize(
    "text,needle",
    [
        ("coquill: 3\nfields:\n  a: {required: yes}\n", "true or false"),
        ("coquill: 3\nfields:\n  a: {type: string}\n", "type"),
        ("coquill: 3\nfields:\n  a: {min_items: one}\n", "whole number"),
        ("coquill: 3\nmeta: {status: final}\n", "status"),
        (
            "coquill: 3\nmeta:\n  approved: {by: X, on: 10/12/2026, template_sha256: a}\n",
            "YYYY-MM-DD",
        ),
        (
            "coquill: 3\nrules:\n  - {id: r, check: a, message: m, severity: note}\n",
            "severity",
        ),
        ("coquill: 3\nfields:\n  a: {display: value}\n", "display"),
    ],
)
def test_bad_values_are_ovl001(text, needle):
    _, findings = parse_overlay(text)
    assert codes(findings) == ["OVL001"]
    assert needle in findings[0].message


@pytest.mark.req("ENG-7")
def test_broken_yaml_is_ovl001_with_line(tmp_path):
    p = tmp_path / "coquill.yaml"
    p.write_text("coquill: 3\nfields:\n  a: {label: [unclosed\n", encoding="utf-8")
    ov, findings = load_overlay(p)
    assert codes(findings) == ["OVL001"]
    assert "not valid YAML" in findings[0].message
    assert findings[0].location.line is not None
    assert ov.fields == {}


@pytest.mark.req("ENG-7")
def test_rule_without_id_gets_one_and_duplicate_id_is_flagged():
    ov, findings = parse_overlay(
        "coquill: 3\nrules:\n  - {check: a >= b, message: m}\n"
        "  - {id: rule1, check: c, message: n}\n"
    )
    assert ov.rules[0].id == "rule1"
    assert codes(findings) == ["OVL001"]
    assert "twice" in findings[0].message


@pytest.mark.req("ENG-7")
def test_choice_label_shorthand_and_list_of_aliases():
    ov, findings = parse_overlay(
        "coquill: 3\nmeta: {aliases: consultancy}\n"
        "fields:\n  pm:\n    choices: {cash: Cash, card: }\n"
    )
    assert findings == []
    assert ov.meta.aliases == ["consultancy"]
    assert ov.fields["pm"].choices["cash"].label == "Cash"
    assert ov.fields["pm"].choices["card"].label is None


@pytest.mark.req("ENG-7")
def test_dump_round_trips():
    ov, _ = parse_overlay(FULL)
    text = dump_overlay(ov)
    again, findings = parse_overlay(text)
    assert findings == []
    again.lines = ov.lines  # lines describe the text, not the content
    assert again == ov
    assert text.startswith('coquill: "3"') or text.startswith("coquill: '3'")


@pytest.mark.req("ENG-7", "D6")
def test_dump_quotes_words_yaml_would_retype():
    ov, _ = parse_overlay(
        "coquill: 3\nfields:\n  country: {default: No}\n  agreed:\n"
        "    choices: {yes: {label: Yes}, no: {label: No}}\n"
    )
    text = dump_overlay(ov)
    again, _ = parse_overlay(text)
    assert again.fields["country"].default == "No"
    assert list(again.fields["agreed"].choices) == ["yes", "no"]
    assert '"No"' in text and '"yes"' in text


@pytest.mark.req("ENG-7")
def test_lines_map_key_paths_to_yaml_lines():
    ov, _ = parse_overlay(FULL)
    assert ov.lines["coquill"] == 1
    assert ov.lines["meta.approved.on"] == 10
    assert ov.lines["fields.payment_method.choices.cheque"] == 20
    assert ov.lines["fields.milestones.fields.due_date"] == 31
    assert ov.lines["rules.0.check"] == 36
    assert "lines" not in dump_overlay(ov)
