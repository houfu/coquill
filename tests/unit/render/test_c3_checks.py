"""Completeness and rules before rendering (ENG-4, ENG-2, GEN-4)."""

from __future__ import annotations

import pytest

from c3_helpers import compile_docx, entry, job_with, make_docx
from coquill_engine.render.checks import completeness, evaluate_rules
from coquill_engine.schema.common import Severity
from coquill_engine.schema.job import RuleAck, SourceKind, ValueState

PARAS = [
    "Client: {{ client_name }}",
    "{% if include_bank %}Bank: {{ bank_name }}{% endif %}",
    "{% if include_ip %}IP clause.{% endif %}",
    "Fee {{ fee }} from {{ start_date }} to {{ end_date }}; notes {{ notes }}",
    "{%p for m in milestones %}",
    "{{ m.title }}",
    "{%p endfor %}",
]
OVERLAY = """coquill: 3
fields:
  fee: {type: money, currency: SGD}
  notes: {required: false}
  milestones: {min_items: 2}
rules:
  - id: end_after_start
    check: end_date > start_date
    message: "The end date must be after the start date."
    severity: error
  - id: fee_small
    check: fee >= 1000
    message: "A fee under SGD 1,000 is unusual."
    severity: warning
  - id: fee_cap
    check: fee <= 100000
    message: "Fees over SGD 100,000 need partner approval."
    severity: escalate
  - id: notes_order
    check: notes > 'a'
    message: "Never evaluated while notes are skipped."
    severity: error
"""


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


@pytest.fixture
def compiled(tmp_path):
    return compile_docx(make_docx(tmp_path / "t.docx", PARAS), OVERLAY, tmp=tmp_path)


def money(amount):
    return {"amount": amount, "currency": "SGD"}


def full(**over):
    values = {
        "client_name": "Acme",
        "include_bank": True,
        "bank_name": "DBS",
        "include_ip": False,
        "fee": money("5000.00"),
        "start_date": "2026-01-01",
        "end_date": "2026-06-30",
        "notes": entry(None, state=ValueState.SKIPPED),
    }
    values.update(over)
    rows = [{"title": "One"}, {"title": "Two"}]
    return job_with(
        {k: v for k, v in values.items() if v is not None}, {"milestones": rows}
    )


@pytest.mark.req("ENG-4")
def test_complete_job_has_no_gaps_and_no_rule_findings(compiled):
    assert completeness(full(), compiled) == []
    assert evaluate_rules(full(), compiled) == []


@pytest.mark.req("ENG-4", "GEN-4")
def test_each_gap_kind_is_listed(compiled):
    job = full(
        client_name=None,
        bank_name=entry(
            "DBS", state=ValueState.NEEDS_CONFIRM, kind=SourceKind.SUGGESTED
        ),
        start_date=entry(None, state=ValueState.PENDING, reason="not signed yet"),
    )
    job.lists["milestones"] = job.lists["milestones"][:1]
    gaps = {(g.field, g.reason) for g in completeness(job, compiled)}
    assert gaps == {
        ("client_name", "missing"),
        ("bank_name", "confirm"),
        ("start_date", "pending"),
        ("milestones", "min_items"),
    }


@pytest.mark.req("ENG-4")
def test_item_field_gaps_use_one_based_paths(compiled):
    job = full()
    del job.lists["milestones"][1].fields["title"]
    assert [(g.field, g.reason) for g in completeness(job, compiled)] == [
        ("milestones[2].title", "missing")
    ]


@pytest.mark.req("ENG-4")
def test_closed_and_hidden_fields_are_not_gaps(compiled):
    job = full(include_bank=False, bank_name=None)
    assert completeness(job, compiled) == []
    # gate unanswered: the gate is the gap, not the field behind it
    job = full(include_bank=None, bank_name=None)
    assert [(g.field, g.reason) for g in completeness(job, compiled)] == [
        ("include_bank", "missing")
    ]


@pytest.mark.req("ENG-4")
def test_draft_tolerates_pending_values_but_not_pending_gates(compiled):
    job = full(
        client_name=None,
        start_date=entry(None, state=ValueState.PENDING),
        include_ip=entry(None, state=ValueState.PENDING),
    )
    gaps = completeness(job, compiled, draft=True)
    # include_ip opens no field (gates == []) but its test chooses a branch
    assert [(g.field, g.reason) for g in gaps] == [("include_ip", "pending_gate")]


@pytest.mark.req("ENG-4", "ENG-2")
def test_rule_severity_is_the_rules_own(compiled):
    job = full(end_date="2025-12-31", fee=money("500.00"))
    by_rule = {f.subject: f for f in evaluate_rules(job, compiled)}
    assert set(by_rule) == {"end_after_start", "fee_small"}
    assert by_rule["end_after_start"].code == "RUL001"
    assert by_rule["end_after_start"].severity is Severity.ERROR
    assert (
        by_rule["end_after_start"].message
        == "The end date must be after the start date."
    )
    assert by_rule["fee_small"].severity is Severity.WARNING


@pytest.mark.req("ENG-2", "ENG-4")
def test_escalate_rule_needs_a_recorded_acknowledgement(compiled):
    job = full(fee=money("250000.00"))
    findings = evaluate_rules(job, compiled)
    assert [(f.code, f.subject, f.severity) for f in findings] == [
        ("RUL001", "fee_cap", Severity.ESCALATE),
        ("RUL002", "fee_cap", Severity.ESCALATE),
    ]
    assert [(g.field, g.reason) for g in completeness(job, compiled)] == [
        ("fee_cap", "ack")
    ]
    # an ack for another rule does not count; an ack for this one does
    job.acks.append(RuleAck(rule_id="fee_small", at="2026-12-01T09:00:00Z", turn=3))
    assert ("fee_cap", "ack") in [
        (g.field, g.reason) for g in completeness(job, compiled, draft=True)
    ]
    job.acks.append(RuleAck(rule_id="fee_cap", at="2026-12-01T09:00:00Z", turn=4))
    assert completeness(job, compiled) == []
    findings = evaluate_rules(job, compiled)
    assert [(f.code, f.data["acknowledged"]) for f in findings] == [("RUL001", True)]


@pytest.mark.req("ENG-4")
def test_rules_reading_unanswered_or_skipped_values_are_not_evaluated(compiled):
    """A rule reading an unanswered, pending or skipped value neither fails
    nor passes: it is not evaluated (decided from the names it reads)."""
    job = full(end_date=None)
    assert all(f.subject != "end_after_start" for f in evaluate_rules(job, compiled))
    job = full(end_date=entry(None, state=ValueState.PENDING))
    assert all(f.subject != "end_after_start" for f in evaluate_rules(job, compiled))
    assert all(f.subject != "notes_order" for f in evaluate_rules(full(), compiled))
    # once notes has a value the same rule is evaluated (and here fails)
    job = full(notes=entry("a", state=ValueState.SET))
    assert [f.subject for f in evaluate_rules(job, compiled)] == ["notes_order"]


TYPED = """coquill: 3
fields:
  start_date: {type: date}
  end: {type: text}
  qty: {type: text}
  cap: {type: number}
rules:
  - id: ends_after
    check: end >= start_date
    message: "The end must not be before the start."
  - id: qty_cap
    check: qty <= cap
    message: "Too many."
"""


@pytest.mark.req("ENG-4", "ENG-2")
def test_a_rule_that_cannot_be_evaluated_is_a_refusal_not_a_pass(tmp_path):
    from coquill_engine.render.renderer import render_job
    from coquill_engine.errors import IncompleteError

    template = make_docx(
        tmp_path / "r.docx", ["{{ start_date }} {{ end }} {{ qty }} {{ cap }}"]
    )
    compiled = compile_docx(template, TYPED, tmp=tmp_path)
    job = job_with(
        {
            "start_date": "2026-01-01",
            "end": "1 December 2025",
            "qty": "500",
            "cap": "10",
        }
    )
    found = {f.subject: f for f in evaluate_rules(job, compiled)}
    assert set(found) == {"ends_after", "qty_cap"}
    f = found["ends_after"]
    assert f.severity is Severity.ERROR
    assert "end (text)" in f.message and "start_date (date)" in f.message
    assert found["qty_cap"].data["types"] == {"qty": "text", "cap": "number"}
    d = tmp_path / "out"
    with pytest.raises(IncompleteError) as exc:
        render_job(job, compiled, template, d, pdf=False)
    assert {(g["field"], g["reason"]) for g in exc.value.details["gaps"]} == {
        ("ends_after", "rule"),
        ("qty_cap", "rule"),
    }
    # still "not evaluated" (decided from its names) when a value is unanswered
    del job.scalars["end"]
    assert "ends_after" not in {f.subject for f in evaluate_rules(job, compiled)}


@pytest.mark.req("ENG-4", "ENG-2")
def test_a_well_typed_rule_still_passes_and_fails(compiled):
    assert evaluate_rules(full(end_date="2026-06-30"), compiled) == []
    failed = evaluate_rules(full(end_date="2025-06-30"), compiled)
    assert [(f.subject, f.severity) for f in failed] == [
        ("end_after_start", Severity.ERROR)
    ]


# --- rules and the empty string (DESIGN §25, RD9) -------------------------------

EMPTY = """coquill: 3
fields:
  note: {required: false}
rules:
  - id: gold_without_note
    check: "tier == 'gold'"
    when: "note == ''"
    message: "Only gold tiers may leave the note out."
  - id: mixed
    check: "note == '' and code == 'x'"
    message: "Mixed."
  - id: ordered
    check: "note > 'a'"
    message: "Never evaluated while note is skipped."
"""
EMPTY_PARAS = [
    "{% if note == '' %}No note.{% else %}Note: {{ note }}{% endif %}",
    "Tier {{ tier }} code {{ code }}",
]


@pytest.fixture
def empty(tmp_path):
    return compile_docx(
        make_docx(tmp_path / "e.docx", EMPTY_PARAS), EMPTY, tmp=tmp_path
    )


def subjects(job, compiled):
    return {f.subject for f in evaluate_rules(job, compiled)}


@pytest.mark.req("ENG-4", "ENG-2")
def test_a_skipped_value_compared_with_empty_is_evaluated_like_the_template(empty):
    skip = entry(None, state=ValueState.SKIPPED)
    job = job_with({"note": skip, "tier": "silver", "code": "y"})
    got = subjects(job, empty)
    assert "gold_without_note" in got  # the "no note" branch, and the rule fires
    assert "mixed" in got  # note == '' is TRUE, code == 'x' is FALSE
    assert "ordered" not in got  # any other read of a skipped value waits
    job.scalars["tier"] = entry("gold")
    assert "gold_without_note" not in subjects(job, empty)


@pytest.mark.req("ENG-4", "ENG-2")
def test_a_given_note_or_an_unknown_operand_keeps_the_old_behaviour(empty):
    job = job_with({"note": "see annex", "tier": "silver", "code": "x"})
    got = subjects(job, empty)
    assert "gold_without_note" not in got  # when is FALSE
    assert "ordered" not in got  # 'see annex' > 'a' passes
    # Kleene: note == '' TRUE and code unanswered -> unknown, not evaluated
    skip = entry(None, state=ValueState.SKIPPED)
    job = job_with({"note": skip, "tier": "gold"})
    assert "mixed" not in subjects(job, empty)
    # and with code skipped: code == 'x' is unknown, so is the whole check
    job = job_with({"note": skip, "tier": "gold", "code": skip})
    assert "mixed" not in subjects(job, empty)
