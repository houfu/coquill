"""WP-B: merging the overlay into derived fields, and drift (DESIGN.md §7.2-§7.3,
PRD §5.3 drift table). Uses a hand-built CompiledTemplate and the real
values.parse / expr.model."""

from __future__ import annotations

import pytest

from wpb_overlay_fakes import TEMPLATE_SHA

from coquill_engine.schema.common import FieldType, Severity, Story, TemplateStatus
from coquill_engine.template.overlay import merge, parse_overlay


def run(compiled, text, sha=TEMPLATE_SHA):
    ov, load_findings = parse_overlay(text)
    assert load_findings == []
    return merge(compiled, ov, template_sha256=sha)


def codes(findings):
    return sorted(f.code for f in findings)


def errors(findings):
    return [f for f in findings if f.severity is Severity.ERROR]


APPROVED_READY = """\
coquill: 3
meta:
  status: ready
  approved: {{by: A. Reviewer, on: 2026-12-10, template_sha256: {sha}}}
"""


# ---- ENG-7 acceptance: a pack with no overlay works ------------------------


@pytest.mark.req("ENG-7")
def test_no_overlay_works_with_derived_wording(make_consulting):
    c = make_consulting()
    before = {n: (s.label, s.ask, s.type) for n, s in c.fields.items()}
    findings = merge(c, None, template_sha256=TEMPLATE_SHA)
    assert findings == []
    assert {n: (s.label, s.ask, s.type) for n, s in c.fields.items()} == before
    assert c.overlay.status is TemplateStatus.DRAFT
    assert c.overlay.display_name == "Consulting agreement"


# ---- ENG-7 acceptance: an edited approved template drops to needs_review -----


@pytest.mark.req("ENG-7")
def test_edited_approved_template_drops_to_needs_review(make_consulting):
    c = make_consulting()
    findings = run(c, APPROVED_READY.format(sha="b" * 64))
    ovl005 = [f for f in findings if f.code == "OVL005"]
    assert len(ovl005) == 1
    assert ovl005[0].severity is Severity.WARNING
    assert c.overlay.status is TemplateStatus.NEEDS_REVIEW
    assert c.overlay.declared_status is TemplateStatus.READY
    assert c.overlay.approved_match is False
    # Generation proceeds: nothing the drift added is an error.
    assert errors(findings) == []


@pytest.mark.req("ENG-7")
def test_unchanged_approved_template_stays_ready(make_consulting):
    c = make_consulting()
    findings = run(c, APPROVED_READY.format(sha=TEMPLATE_SHA.upper()))
    assert "OVL005" not in codes(findings)
    assert c.overlay.status is TemplateStatus.READY
    assert c.overlay.approved_match is True
    assert c.overlay.approved_by == "A. Reviewer"
    assert c.overlay.approved_on == "2026-12-10"


@pytest.mark.req("ENG-7")
def test_ready_without_approval_is_draft(make_consulting):
    c = make_consulting()
    findings = run(c, "coquill: 3\nmeta: {status: ready}\n")
    assert "OVL013" in codes(findings)
    assert c.overlay.status is TemplateStatus.DRAFT


# ---- drift table rows ---------------------------------------------------------


@pytest.mark.req("ENG-7")
def test_template_variable_not_in_overlay_is_still_asked_with_warning(make_consulting):
    c = make_consulting()
    findings = run(c, "coquill: 3\nfields:\n  client_name: {label: Client}\n")
    ovl002 = {f.subject for f in findings if f.code == "OVL002"}
    assert "fee" in ovl002 and "payment_method" in ovl002
    assert all(f.severity is Severity.WARNING for f in findings if f.code == "OVL002")
    assert "fee" in c.fields  # still asked
    assert c.fields["fee"].label == "Fee"
    assert c.fields["fee"].ask == "What is the fee?"
    loc = next(f for f in findings if f.subject == "fee").location
    assert loc.story is Story.BODY and loc.paragraph == 3


@pytest.mark.req("ENG-7")
def test_overlay_field_no_longer_in_template_is_ignored_with_warning(make_consulting):
    c = make_consulting()
    text = "coquill: 3\nfields:\n  client_name: {}\n  retainer_amount: {type: money}\n"
    findings = run(c, text)
    ovl003 = [f for f in findings if f.code == "OVL003"]
    assert [f.subject for f in ovl003] == ["retainer_amount"]
    assert ovl003[0].severity is Severity.WARNING
    assert ovl003[0].location.story is Story.OVERLAY
    assert ovl003[0].location.line == 4
    assert "retainer_amount" not in c.fields


@pytest.mark.req("ENG-7")
@pytest.mark.parametrize(
    "name,declared",
    [
        ("include_bank_details", "text"),  # boolean must agree
        ("milestones", "text"),  # list must agree
        ("payment_method", "text"),  # template choice may not become text
        ("fee", "date"),  # number may become money only
    ],
)
def test_type_conflict_is_an_error(make_consulting, name, declared):
    c = make_consulting()
    derived = c.fields[name].type
    findings = run(c, f"coquill: 3\nfields:\n  {name}: {{type: {declared}}}\n")
    ovl004 = [f for f in findings if f.code == "OVL004"]
    assert len(ovl004) == 1
    assert ovl004[0].severity is Severity.ERROR  # compile stops; start refuses
    assert declared in ovl004[0].message
    assert c.fields[name].type is derived  # the template's type is kept


@pytest.mark.req("ENG-7")
@pytest.mark.parametrize(
    "name,declared",
    [
        ("client_name", "text_block"),
        ("client_name", "email"),
        ("fee", "money"),
        ("effective_date", "text"),  # suffix-derived: migrate's default
        ("consultant_signature_date", "date"),
    ],
)
def test_compatible_type_narrowing(make_consulting, name, declared):
    c = make_consulting()
    findings = run(c, f"coquill: 3\nfields:\n  {name}: {{type: {declared}}}\n")
    assert "OVL004" not in codes(findings)
    assert c.fields[name].type.value == declared
    assert c.fields[name].type_source == "overlay"


# ---- wording, choices, defaults ------------------------------------------------


@pytest.mark.req("ENG-7")
def test_wording_and_settings_win(make_consulting):
    c = make_consulting()
    run(
        c,
        "coquill: 3\nfields:\n"
        "  client_name: {label: Client, help: As on ACRA, example: Acme Pte. Ltd.}\n"
        "  fee: {type: money, currency: SGD, format: money, required: false}\n"
        "  include_bank_details: {label: Bank details, default: 'false'}\n"
        "  milestones:\n    label: Milestone\n    min_items: 1\n    max_items: 20\n"
        "    fields:\n      due_date: {format: d MMMM yyyy, label: Due}\n",
    )
    cn = c.fields["client_name"]
    assert (cn.label, cn.ask, cn.help, cn.enriched) == (
        "Client",
        "What is the client?",
        "As on ACRA",
        True,
    )
    fee = c.fields["fee"]
    assert (fee.type, fee.currency, fee.required) == (FieldType.MONEY, "SGD", False)
    b = c.fields["include_bank_details"]
    assert b.ask == "Bank details?" and b.default is False and b.required is False
    ms = c.fields["milestones"]
    assert (ms.label, ms.ask, ms.min_items, ms.max_items) == (
        "Milestone",
        "Add a milestone?",
        1,
        20,
    )
    assert ms.item_fields["due_date"].format == "d MMMM yyyy"
    assert ms.item_fields["due_date"].label == "Due"


@pytest.mark.req("ENG-7")
def test_item_field_drift(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\nfields:\n  milestones:\n    fields:\n"
        "      due_date: {}\n      amount: {type: money}\n",
    )
    assert ("OVL002", "milestones.title") in {(f.code, f.subject) for f in findings}
    assert ("OVL003", "milestones.amount") in {(f.code, f.subject) for f in findings}


@pytest.mark.req("ENG-7", "ENG-2")
def test_overlay_choices_add_keys_and_labels_never_drop_derived(make_consulting):
    """The removed v3 example: config offered cheque/crypto, template tests check.
    Merge keeps the tested `check` (so the compiler can raise TPL013) and adds
    the overlay's keys as derived=False."""
    c = make_consulting()
    run(
        c,
        "coquill: 3\nfields:\n  payment_method:\n    choices:\n"
        "      bank_transfer: {label: Bank transfer, help: Adds clause 4.1}\n"
        "      cheque: {label: Cheque}\n      crypto: {}\n",
    )
    pm = c.fields["payment_method"]
    keys = [(ch.key, ch.label, ch.derived) for ch in pm.choices]
    assert keys == [
        ("bank_transfer", "Bank transfer", True),
        ("cheque", "Cheque", False),
        ("crypto", "Crypto", False),
        ("check", "Check", True),
    ]
    assert pm.choices[0].help == "Adds clause 4.1"


@pytest.mark.req("ENG-7", "D6")
def test_yes_no_choice_keys_match_template_strings(make_compiled, make_spec):
    from coquill_engine.schema.compiled import ChoiceSpec

    from wpb_overlay_fakes import body

    s = make_spec(
        "agreed",
        FieldType.CHOICE,
        choices=[
            ChoiceSpec("yes", "Yes", tested_at=[body(1)]),
            ChoiceSpec("no", "No", tested_at=[body(2)]),
        ],
    )
    c = make_compiled(s)
    findings = run(
        c,
        "coquill: 3\nfields:\n  agreed:\n    choices:\n"
        "      yes: {label: Agreed}\n      no: {label: Not agreed}\n",
    )
    assert findings == []
    assert [(ch.key, ch.label, ch.derived) for ch in s.choices] == [
        ("yes", "Agreed", True),
        ("no", "Not agreed", True),
    ]


@pytest.mark.req("ENG-7", "D6", "ENG-6")
def test_default_no_on_text_field_stays_text(make_consulting):
    c = make_consulting()
    findings = run(c, "coquill: 3\nfields:\n  client_name: {default: No}\n")
    assert "OVL010" not in codes(findings)
    assert c.fields["client_name"].default == "No"
    assert c.fields["client_name"].default_source == "overlay"


@pytest.mark.req("ENG-7", "ENG-6")
def test_defaults_are_parsed_against_the_effective_type(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\nfields:\n  effective_date: {default: today}\n"
        "  fee: {type: money, currency: SGD, default: 'SGD 48,000'}\n"
        "  payment_method:\n    choices: {bank_transfer: {}, check: {label: Cheque}}\n"
        "    default: Cheque\n",
    )
    assert "OVL010" not in codes(findings)
    assert c.fields["effective_date"].default == "today"
    assert c.fields["fee"].default == {"amount": "48000.00", "currency": "SGD"}
    assert c.fields["payment_method"].default == "check"


@pytest.mark.req("ENG-7", "ENG-6")
@pytest.mark.parametrize(
    "line",
    [
        "fee: {default: lots}",
        "include_bank_details: {default: maybe}",
        "effective_date: {default: next Friday}",
        "effective_date: {default: 5/12/2026}",  # ambiguous: not guessed
        "milestones: {default: x}",
    ],
)
def test_bad_default_is_ovl010(make_consulting, line):
    c = make_consulting()
    findings = run(c, f"coquill: 3\nfields:\n  {line}\n")
    ovl010 = [f for f in findings if f.code == "OVL010"]
    assert len(ovl010) == 1 and ovl010[0].severity is Severity.ERROR
    assert ovl010[0].location.line == 3


# ---- groups, rules, computed, naming, meta ------------------------------------


@pytest.mark.req("ENG-7")
def test_groups_set_order_and_unknown_members_are_stale(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\ngroups:\n"
        "  - {id: money, title: Money, fields: [fee, payment_method, retainer]}\n"
        "  - {id: parties, title: Parties, fields: [client_name]}\n",
    )
    assert c.order[:3] == ["fee", "payment_method", "client_name"]
    assert set(c.order) == set(c.fields)
    assert [g.id for g in c.groups] == ["money", "parties"]
    assert c.fields["fee"].group == "money"
    assert c.fields["effective_date"].group is None
    assert [c.fields[n].order for n in c.order] == list(range(len(c.order)))
    assert ("OVL003", "retainer") in {(f.code, f.subject) for f in findings}


@pytest.mark.req("ENG-2", "ENG-7")
def test_rules_compile_to_rule_specs_with_escalate(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\nrules:\n"
        "  - id: sign_after_start\n    check: consultant_signature_date >= effective_date\n"
        "    message: Cannot sign before start.\n    severity: escalate\n"
        "    fields: [consultant_signature_date, effective_date]\n",
    )
    assert errors(findings) == []
    (rule,) = c.rules
    assert rule.severity is Severity.ESCALATE
    assert rule.check.src == "consultant_signature_date >= effective_date"
    assert rule.check.names == ["consultant_signature_date", "effective_date"]


@pytest.mark.req("ENG-7")
def test_rule_with_unknown_name_and_bad_expression(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\nrules:\n"
        "  - {id: a, check: signing_date >= effective_date, message: m}\n"
        "  - {id: b, check: 'fee * 2 > 10', message: m}\n",
    )
    got = {(f.code, f.subject) for f in findings}
    assert ("OVL008", "rule a") in got
    assert ("OVL007", "rule b") in got
    assert c.rules == []


@pytest.mark.req("ENG-7", "ENG-10")
def test_computed_values(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\ncomputed:\n  milestone_count: milestones|length\n"
        "  total_fee: {expr: fee * 1.09, type: money}\n  fee: fee * 2\n"
        "  bad: retainer * 2\n",
    )
    got = {(f.code, f.subject) for f in findings}
    assert ("OVL009", "fee") in got
    assert ("OVL008", "computed bad") in got
    assert set(c.computed) == {"milestone_count", "total_fee"}
    assert c.computed["total_fee"].type is FieldType.MONEY


@pytest.mark.req("ENG-7")
def test_naming_pattern_checked(make_consulting):
    c = make_consulting()
    findings = run(
        c, 'coquill: 3\nnaming: "consulting_{{ client_name|slug }}_{{ start|iso }}"\n'
    )
    assert ("OVL008", "naming") in {(f.code, f.subject) for f in findings}
    c = make_consulting()
    findings = run(
        c,
        'coquill: 3\nnaming: "consulting_{{ client_name|slug }}_{{ effective_date|iso }}"\n',
    )
    assert findings == [f for f in findings if f.code == "OVL002"]
    assert c.naming.startswith("consulting_")


@pytest.mark.req("ENG-7", "ENG-6")
def test_meta_locale_review_scrub_hints(make_consulting):
    c = make_consulting()
    findings = run(
        c,
        "coquill: 3\nmeta: {display_name: Consulting, locale: en-GB, category: legal}\n"
        "review: required\nscrub: {keep: ['custom:MatterType']}\n"
        "hints:\n  - {field: client_name, note: ACRA name}\n  - {field: gone, note: x}\n",
    )
    got = {(f.code, f.subject) for f in findings}
    assert ("OVL011", "meta.locale") in got
    assert ("OVL003", "gone") in got
    assert c.overlay.display_name == "Consulting"
    assert c.overlay.review_required is True
    assert c.scrub_keep == ["custom:MatterType"]
    assert c.hints == [{"field": "client_name", "note": "ACRA name"}]


@pytest.mark.req("ENG-7", "ENG-6")
def test_merge_validates_defaults_with_the_given_today(make_consulting, monkeypatch):
    """`5/12` takes the year from `today`; merge uses the date it is given."""
    import datetime as dt

    from coquill_engine.values import parse as vparse

    seen = []
    real = vparse.parse_value

    def spy(spec, text, *, today, **kw):
        seen.append(today)
        return real(spec, text, today=today, **kw)

    monkeypatch.setattr(vparse, "parse_value", spy)
    c = make_consulting()
    ov, _ = parse_overlay("coquill: 3\nfields:\n  client_name: {default: Acme}\n")
    merge(c, ov, template_sha256=TEMPLATE_SHA, today=dt.date(2030, 1, 2))
    assert seen == [dt.date(2030, 1, 2)]
    c = make_consulting()
    merge(c, ov, template_sha256=TEMPLATE_SHA)  # default: the engine clock
    assert seen[-1] == dt.date(2026, 12, 1)  # COQUILL_NOW in conftest
