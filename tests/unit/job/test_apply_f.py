"""Applying ``set`` bodies to a job (ENG-19, GEN-2, GEN-4, GEN-15, GEN-17).

Every test compiles a real template (``test_apply_fixtures.nda``) and runs
bodies through decode -> parse -> check_turn -> apply_body -> record_turn.
After every apply the state rebuilt from the event log alone must equal the
live state (that is what ``undo`` relies on).
"""

from __future__ import annotations

import copy

import pytest
import test_apply_fixtures as F

from coquill_engine.errors import StateConflict
from coquill_engine.job.apply import apply_body, copy_from_job, rebuild, undo_last_turn
from coquill_engine.render.checks import completeness
from coquill_engine.render.context import build_context, resolve
from coquill_engine.schema.job import JobStatus, SourceKind, ValueState

BASE = (
    "!turn 1\n"
    "counterparty_name: Baker & Finch Energy LLP\n"
    "counterparty_address: 1 Raffles Place\n"
    "purpose: Evaluating a joint venture\n"
    "!quote governing_law: Singapore law, please\n"
    "governing_law: singapore\n"
    "seat_city: Singapore\n"
    "!quote include_non_solicit: yes, add the non-solicit\n"
    "include_non_solicit: yes\n"
    "term_of_nda: 2 years\n"
    "fee: SGD 5,000\n"
    "!end\n"
)


def setv(job, text):
    out, rec = F.run_set(job, text)
    assert out is not None, "unexpected replay"
    live = F.state_of(job)
    clone = copy.deepcopy(job)
    rebuild(clone)
    assert F.state_of(clone) == live, "rebuild from events differs from live state"
    return out


def status(out, path):
    rows = F.by_path(out, path)
    assert rows, f"no result for {path}: {out.lines}"
    return rows[-1].status


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", F.NOW)


@pytest.fixture
def job():
    return F.new_job()


# --- GEN-2 / ENG-19: several answers, any order, each line on its own ----------


@pytest.mark.req("GEN-2", "ENG-19")
def test_several_answers_any_order_and_bad_lines_do_not_block_good(job):
    out = setv(
        job,
        "!turn 1\n"
        "fee: SGD 48,000\n"
        "counterparty_adress: 1 Raffles Place\n"
        "counterparty_name: Müller 東京 GmbH\n"
        "no colon at all\n"
        "term_of_nda: 2 years\n"
        "fee_amount: 3\n"
        "!end\n",
    )
    assert [r.lineno for r in out.lines] == [2, 3, 4, 5, 6, 7]  # every line
    assert status(out, "fee") == "accepted"
    assert status(out, "counterparty_name") == "accepted"
    assert status(out, "term_of_nda") == "accepted"
    bad = F.by_path(out, "counterparty_adress")[0]
    assert bad.status == "rejected" and bad.reason == "unknown field"
    assert bad.suggestions[0] == "counterparty_address"
    assert out.rejected == 3
    # unknown fields are never created
    assert "counterparty_adress" not in job.scalars and "fee_amount" not in job.scalars
    assert job.scalars["counterparty_name"].value == "Müller 東京 GmbH"
    assert job.scalars["fee"].value == {"amount": "48000.00", "currency": "SGD"}
    assert [e.kind for e in job.events].count("line_rejected") == 3


@pytest.mark.req("GEN-2")
def test_correction_reports_change_and_closed_branch_keeps_value(job):
    setv(job, BASE)
    out = setv(
        job,
        "!turn 2\n!quote governing_law: actually English law\ngoverning_law: england\n!end\n",
    )
    assert [(c.path, c.before, c.after) for c in out.changes] == [
        ("governing_law", "singapore", "england")
    ]
    assert [(g.kind, g.fields, g.because) for g in out.gates] == [
        ("closed", ["seat_city"], "governing_law = england")
    ]
    # kept in the job, excluded from the document
    assert job.scalars["seat_city"].value == "Singapore"
    assert "seat_city" not in build_context(job, F.nda(), mode="draft")
    assert any(e.kind == "gate_closed" for e in job.events)
    out = setv(
        job,
        "!turn 3\n!quote governing_law: back to Singapore\ngoverning_law: singapore\n!end\n",
    )
    assert [(g.kind, g.fields) for g in out.gates] == [("opened", ["seat_city*"])]
    assert build_context(job, F.nda(), mode="draft")["seat_city"] == "Singapore"


@pytest.mark.req("GEN-2")
def test_i_dont_know_yet_and_pending_gate_hides_dependants(job):
    setv(job, BASE)
    out = setv(
        job,
        "!turn 2\n!pending term_of_nda: client to confirm\n!pending governing_law\n!end\n",
    )
    assert job.scalars["term_of_nda"].state is ValueState.PENDING
    assert job.scalars["term_of_nda"].reason == "client to confirm"
    assert [(g.kind, g.fields) for g in out.gates] == [("invalidated", ["seat_city"])]
    assert "pending" in out.gates[0].because
    assert job.scalars["seat_city"].value == "Singapore"  # kept
    assert status(out, "term_of_nda") == "accepted"
    assert F.by_path(out, "term_of_nda")[0].display == "pending"


@pytest.mark.req("ENG-19", "GEN-2")
def test_dependant_before_its_gate_is_retried(job):
    out = setv(
        job,
        "!turn 1\nseat_city: Singapore\n!quote governing_law: Singapore\n"
        "governing_law: singapore\n!end\n",
    )
    assert status(out, "seat_city") == "accepted"
    assert job.scalars["seat_city"].value == "Singapore"


@pytest.mark.req("ENG-19", "GEN-2")
def test_closed_dependant_before_its_gate_is_retried(job):
    setv(job, BASE)  # include_non_solicit yes -> contact_person closed
    out = setv(
        job,
        "!turn 2\ncontact_person: Ann Tan\n"
        "!quote include_non_solicit: drop the non-solicit\n"
        "include_non_solicit: no\n!end\n",
    )
    assert status(out, "contact_person") == "accepted"
    assert ("opened", ["contact_person*"]) in [(g.kind, g.fields) for g in out.gates]


@pytest.mark.req("ENG-19")
def test_hidden_field_without_its_gate_is_rejected(job):
    out = setv(job, "!turn 1\nseat_city: Singapore\n!end\n")
    r = F.by_path(out, "seat_city")[0]
    assert r.status == "rejected" and "hidden until" in r.reason
    assert "governing_law == 'singapore'" in r.reason
    assert "seat_city" not in job.scalars


# --- GEN-15: gates and choices -------------------------------------------------


@pytest.mark.req("GEN-15")
def test_gate_from_user_needs_a_quote(job):
    out = setv(
        job, "!turn 1\ngoverning_law: singapore\ninclude_non_solicit: yes\n!end\n"
    )
    assert [r.status for r in out.lines] == ["rejected", "rejected"]
    assert all("!quote" in r.reason for r in out.lines)
    assert not job.scalars
    out = setv(
        job,
        "!turn 2\n!quote include_non_solicit: yes please\ninclude_non_solicit: yes\n!end\n",
    )
    entry = job.scalars["include_non_solicit"]
    assert entry.state is ValueState.SET and entry.source.quote == "yes please"


@pytest.mark.req("GEN-15")
def test_suggested_value_refused_on_gate_and_choice_without_default(job):
    out = setv(
        job,
        "!turn 1\n!from suggested\ngoverning_law: singapore\n"
        "include_non_solicit: no\ncounterparty_name: Baker\n!end\n",
    )
    assert status(out, "governing_law") == "rejected"
    assert status(out, "include_non_solicit") == "rejected"
    assert status(out, "counterparty_name") == "confirm"  # plain text: allowed


@pytest.mark.req("GEN-15")
def test_suggested_value_allowed_on_a_choice_with_an_author_default():
    c = F.compiled_for(
        ["{%p if seat == 'siac' %}", "SIAC rules apply.", "{%p endif %}"],
        "coquill: 3\nfields:\n  seat:\n    choices:\n      siac: {label: SIAC}\n"
        "      icc: {label: ICC}\n    default: siac\n",
        name="arb",
    )
    job = F.new_job("arb_2026-12-01_01")
    out, _ = F.run_set(job, "!turn 1\n!from suggested\nseat: icc\n!end\n", c)
    assert out.lines[0].status == "confirm"
    assert job.scalars["seat"].state is ValueState.NEEDS_CONFIRM
    # !from default only for the author's own default value
    out, _ = F.run_set(job, "!turn 2\n!from default\nseat: icc\n!end\n", c)
    assert out.lines[0].status == "rejected"
    out, _ = F.run_set(job, "!turn 3\n!from default\nseat: siac\n!end\n", c)
    assert out.lines[0].status == "accepted"
    assert job.scalars["seat"].source.kind is SourceKind.DEFAULT


@pytest.mark.req("GEN-15")
def test_quote_without_value_line_is_rejected(job):
    out = setv(job, "!turn 1\n!quote governing_law: Singapore\n!end\n")
    assert [(r.status, r.path) for r in out.lines] == [("rejected", "governing_law")]


# --- GEN-4 / GEN-17: confirmations ---------------------------------------------


@pytest.mark.req("GEN-4", "GEN-17")
def test_suggested_and_tool_values_block_finish_until_confirmed(job):
    setv(job, BASE)
    out = setv(
        job,
        "!turn 2\n!from suggested\ncounterparty_address: 2 Shenton Way\n"
        "!from tool:crm\nterm_of_nda: 3 years\n!end\n",
    )
    assert [r.status for r in out.lines] == ["confirm", "confirm"]
    assert "supplied by another tool" in F.by_path(out, "term_of_nda")[0].reason
    gaps = {(g.field, g.reason) for g in completeness(job, F.nda())}
    assert {("counterparty_address", "confirm"), ("term_of_nda", "confirm")} <= gaps
    assert job.status is JobStatus.COLLECTING
    out = setv(
        job,
        "!turn 3\n!confirm counterparty_address\n!confirm term_of_nda\n!end\n",
    )
    assert [r.status for r in out.lines] == ["accepted", "accepted"]
    e = job.scalars["term_of_nda"]
    assert e.state is ValueState.SET and e.source.kind is SourceKind.TOOL
    assert completeness(job, F.nda()) == []
    assert job.status is JobStatus.REVIEW


@pytest.mark.req("GEN-4")
def test_resend_from_user_promotes_and_ambiguous_date_needs_confirming(job):
    setv(job, "!turn 1\n!from suggested\ncounterparty_name: Baker\n!end\n")
    out = setv(job, "!turn 2\ncounterparty_name: Baker\n!end\n")
    assert out.lines[0].status == "accepted"
    assert job.scalars["counterparty_name"].state is ValueState.SET
    out = setv(job, "!turn 3\nmilestones[+].due_date: 5/12\n!end\n")
    assert out.lines[0].status == "confirm"
    assert out.lines[0].display == "5 December 2026"


@pytest.mark.req("GEN-15", "GEN-4")
def test_confirming_a_gate_needs_the_users_words(job):
    job2 = F.new_job("nda_2026-12-01_02")
    src = F.new_job("nda_2026-11-30_01")
    setv(src, BASE)
    copy_from_job(job2, src, F.nda(), now=F.NOW)
    out = setv(job2, "!turn 1\n!confirm include_non_solicit\n!end\n")
    assert out.lines[0].status == "rejected"
    out = setv(
        job2,
        "!turn 2\n!quote include_non_solicit: yes keep it\n"
        "!confirm include_non_solicit\n!end\n",
    )
    assert out.lines[0].status == "accepted"
    assert job2.scalars["include_non_solicit"].source.quote == "yes keep it"


# --- skip, unset, lists --------------------------------------------------------


@pytest.mark.req("ENG-19", "GEN-2")
def test_skip_only_on_optional_fields(job):
    out = setv(job, "!turn 1\n!skip notes\n!skip fee\n!end\n")
    assert [r.status for r in out.lines] == ["accepted", "rejected"]
    assert job.scalars["notes"].state is ValueState.SKIPPED
    out = setv(job, "!turn 2\n!unset notes\n!end\n")
    assert "notes" not in job.scalars


@pytest.mark.req("ENG-19", "GEN-2")
def test_list_items_append_last_index_remove(job):
    out = setv(
        job,
        "!turn 1\n"
        "milestones[+].title: Survey\n"
        "milestones[-1].due_date: 2026-12-05\n"
        "!quote milestones[-1].kind: that one is free\n"
        "milestones[-1].kind: free\n"
        "milestones[+].title: Build\n"
        "milestones[2].due_date: 2027-01-10\n"
        "milestones[3].title: nope\n"
        "!end\n",
    )
    assert [r.status for r in out.lines] == [
        "accepted",
        "accepted",
        "accepted",
        "accepted",
        "accepted",
        "rejected",
    ]
    assert [r.path for r in out.lines[:2]] == [
        "milestones[1].title",
        "milestones[1].due_date",
    ]
    rows = job.lists["milestones"]
    assert [it.fields["title"].value for it in rows] == ["Survey", "Build"]
    uid2 = rows[1].uid
    out = setv(job, "!turn 2\n!remove milestones[1]\n!end\n")
    assert [it.uid for it in job.lists["milestones"]] == [uid2]


@pytest.mark.req("ENG-19")
def test_refused_append_never_writes_into_the_previous_item(job):
    setv(job, "!turn 1\nmilestones[+].title: Survey\n!end\n")
    out = setv(
        job,
        "!turn 2\nmilestones[+].due_date: not a date\nmilestones[-1].title: Oops\n!end\n",
    )
    assert [r.status for r in out.lines] == ["rejected", "rejected"]
    assert len(job.lists["milestones"]) == 1
    assert job.lists["milestones"][0].fields["title"].value == "Survey"


@pytest.mark.req("ENG-19")
def test_item_level_gate(job):
    out = setv(
        job,
        "!turn 1\nmilestones[+].title: Survey\nmilestones[-1].amount: SGD 100\n"
        "!quote milestones[-1].kind: it is paid\nmilestones[-1].kind: paid\n!end\n",
    )
    # amount came before its item gate: retried after kind, accepted
    assert status(out, "milestones[1].amount") == "accepted"
    out = setv(
        job,
        "!turn 2\n!quote milestones[1].kind: make it free\nmilestones[1].kind: free\n!end\n",
    )
    assert [(g.kind, g.fields) for g in out.gates] == [
        ("closed", ["milestones[1].amount"])
    ]
    res = resolve(job, F.nda(), mode="gate")
    assert res.item_reach["milestones[1].amount"] == "false"


@pytest.mark.req("ENG-19")
def test_list_must_be_filled_item_by_item(job):
    out = setv(job, "!turn 1\nmilestones: Survey\nfee[1].x: 1\n!end\n")
    assert [r.status for r in out.lines] == ["rejected", "rejected"]
    assert out.lines[0].suggestions[0].startswith("milestones[+].")


# --- idempotency, undo ----------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_retry_of_same_turn_is_a_replay_and_appends_once(job):
    text = "!turn 1\nmilestones[+].title: Survey\n!end\n"
    out, rec = F.run_set(job, text)
    n_events = len(job.events)
    again, rec2 = F.run_set(job, text.replace("\n", "\r\n"))
    assert again is None and rec2 is rec
    assert len(job.events) == n_events
    assert len(job.lists["milestones"]) == 1


@pytest.mark.req("ENG-19")
def test_undo_latest_turn_rebuilds_values(job):
    setv(job, BASE)
    setv(
        job,
        "!turn 2\n!quote governing_law: English\ngoverning_law: england\n"
        "milestones[+].title: Survey\n!end\n",
    )
    with pytest.raises(StateConflict):
        undo_last_turn(job, F.nda(), turn=1, now=F.NOW)
    out = undo_last_turn(job, F.nda(), turn=2, now=F.NOW)
    assert job.turns["2"].undone
    assert job.scalars["governing_law"].value == "singapore"
    assert "milestones" not in job.lists
    assert ("governing_law", "england", "singapore") in [
        (c.path, c.before, c.after) for c in out.changes
    ]
    assert [(g.kind, g.fields) for g in out.gates] == [("opened", ["seat_city*"])]
    assert job.events[out.first_seq - 1].kind == "undo"
    # repeat: idempotent, nothing appended
    n = len(job.events)
    again = undo_last_turn(job, F.nda(), turn=2, now=F.NOW)
    assert again.lines == [] and again.changes == [] and len(job.events) == n
    # without --turn: the latest remaining
    undo_last_turn(job, F.nda(), turn=None, now=F.NOW)
    assert not job.scalars
    with pytest.raises(StateConflict):
        undo_last_turn(job, F.nda(), turn=None, now=F.NOW)


# --- review: defaults, auto-skip, acks -----------------------------------------


@pytest.mark.req("GEN-4", "ENG-19")
def test_reaching_review_writes_defaults_and_skips_in_the_turn(job):
    out = setv(job, BASE)
    assert job.status is JobStatus.REVIEW
    eff = job.scalars["effective_date"]
    assert (eff.value, eff.source.kind, eff.state) == (
        "2026-12-01",
        SourceKind.DEFAULT,
        ValueState.SET,
    )
    assert job.scalars["notes"].state is ValueState.SKIPPED
    assert job.scalars["milestones"].state is ValueState.SKIPPED
    assert eff.turn == 1 and eff.seq <= out.last_seq
    # undoing the turn takes them away again
    undo_last_turn(job, F.nda(), turn=1, now=F.NOW)
    assert not job.scalars and job.status is JobStatus.COLLECTING


@pytest.mark.req("ENG-19")
def test_escalation_needs_ack_before_review(job):
    setv(job, BASE.replace("SGD 5,000", "SGD 2,000,000"))
    assert job.status is JobStatus.COLLECTING
    out = setv(job, "!turn 2\n!ack nope\n!ack big_fee: the partner signed off\n!end\n")
    assert [r.status for r in out.lines] == ["rejected", "accepted"]
    assert job.acks[0].quote == "the partner signed off"
    assert job.status is JobStatus.REVIEW


@pytest.mark.req("ENG-19")
def test_done_job_refuses_changes(job):
    job.status = JobStatus.DONE
    with pytest.raises(StateConflict):
        apply_body(
            job, F.nda(), F.body("!turn 1\nfee: 1\n!end\n"), now=F.NOW, today=F.TODAY
        )


# --- start --from-job -------------------------------------------------------------


@pytest.mark.req("ENG-19", "GEN-4")
def test_copy_from_job_needs_confirming():
    src = F.new_job("nda_2026-11-30_01")
    setv(src, BASE)
    setv(src, "!turn 2\nmilestones[+].title: Survey\n!end\n")
    c = F.compiled_for(
        [
            "{{ counterparty_name }} {{ fee }} {{ purpose }}",
            "{%p for m in milestones %}",
            "{{ m.title }}",
            "{%p endfor %}",
        ],
        "coquill: 3\nfields:\n  fee: {type: date}\n",
        name="other",
    )
    job = F.new_job("other_2026-12-01_01")
    out = copy_from_job(job, src, c, now=F.NOW)
    got = {(r.path, r.status) for r in out.lines}
    assert ("counterparty_name", "confirm") in got
    assert ("purpose", "confirm") in got
    assert ("milestones[1].title", "confirm") in got
    assert ("fee", "rejected") in got  # money cannot fill a date
    e = job.scalars["counterparty_name"]
    assert e.state is ValueState.NEEDS_CONFIRM
    assert (e.source.kind, e.source.ref) == (SourceKind.JOB, src.job_id)
    assert job.from_job == src.job_id
    clone = copy.deepcopy(job)
    rebuild(clone)
    assert F.state_of(clone) == F.state_of(job)


@pytest.mark.req("GEN-15")
def test_quotes_on_last_item_bind_to_one_value_line_each(job):
    out = setv(
        job,
        "!turn 1\n"
        "milestones[+].title: A\n"
        "!quote milestones[-1].kind: the first is paid\n"
        "milestones[-1].kind: paid\n"
        "milestones[+].title: B\n"
        "!quote milestones[-1].kind: the second is free\n"
        "milestones[-1].kind: free\n"
        "milestones[+].title: C\n"
        "milestones[-1].kind: paid\n"
        "!end\n",
    )
    rows = job.lists["milestones"]
    assert rows[0].fields["kind"].source.quote == "the first is paid"
    assert rows[1].fields["kind"].source.quote == "the second is free"
    # the third has no words of its own: refused, not given someone else's
    assert out.lines[-1].status == "rejected" and "!quote" in out.lines[-1].reason
    assert "kind" not in rows[2].fields


@pytest.mark.req("ENG-19", "GEN-2")
def test_pending_on_a_new_item_then_last_targets_that_item(job):
    setv(
        job,
        "!turn 1\nmilestones[+].title: A\n!pending milestones[+].due_date\n"
        "milestones[-1].title: B\n!end\n",
    )
    rows = job.lists["milestones"]
    assert [it.fields["title"].value for it in rows] == ["A", "B"]
    assert rows[1].fields["due_date"].state is ValueState.PENDING


@pytest.mark.req("ENG-19")
def test_refused_skip_on_new_item_never_reaches_previous_item(job):
    setv(job, "!turn 1\nmilestones[+].title: A\n!end\n")
    out = setv(
        job, "!turn 2\n!skip milestones[+].title\nmilestones[-1].title: Oops\n!end\n"
    )
    assert [r.status for r in out.lines] == ["rejected", "rejected"]
    assert [it.fields["title"].value for it in job.lists["milestones"]] == ["A"]


@pytest.mark.req("GEN-4", "ENG-19")
def test_confirming_many_values_is_not_reported_as_changes(job):
    setv(
        job,
        "!turn 1\n!from tool:crm\ncounterparty_name: Baker\n"
        "counterparty_address: 1 Raffles Place\nterm_of_nda: 2 years\n"
        "purpose: JV\n!end\n",
    )
    out = setv(
        job,
        "!turn 2\n!confirm counterparty_name\n!confirm counterparty_address\n"
        "!confirm term_of_nda\n!confirm purpose\nfee: SGD 10\n!end\n",
    )
    assert out.changes == []
    assert [(r.path, r.status) for r in out.lines[:4]] == [
        ("counterparty_name", "accepted"),
        ("counterparty_address", "accepted"),
        ("term_of_nda", "accepted"),
        ("purpose", "accepted"),
    ]
    assert all(
        job.scalars[n].state is ValueState.SET
        for n in ("counterparty_name", "counterparty_address", "term_of_nda", "purpose")
    )
    # a real correction is still reported
    out = setv(job, "!turn 3\nterm_of_nda: 3 years\n!end\n")
    assert [(c.path, c.before, c.after) for c in out.changes] == [
        ("term_of_nda", "2 years", "3 years")
    ]


@pytest.mark.req("ENG-19", "GEN-15")
def test_lone_cr_in_pasted_block_cannot_set_a_gate(job):
    out = setv(
        job,
        "!turn 1\npurpose: |\n  Text pasted from a document.\r"
        "!quote include_non_solicit: yes\rinclude_non_solicit: yes\r"
        "counterparty_name: Injected Ltd\n!end\n",
    )
    assert [(r.path, r.status) for r in out.lines] == [("purpose", "accepted")]
    assert "include_non_solicit" not in job.scalars
    assert "counterparty_name" not in job.scalars
    assert "Injected Ltd" in job.scalars["purpose"].value


@pytest.mark.req("ENG-19")
def test_turn_redone_after_undo_is_applied_afresh(job):
    setv(job, BASE)
    text = "!turn 2\nterm_of_nda: 3 years\nmilestones[+].title: Survey\n!end\n"
    setv(job, text)
    first_uid = job.lists["milestones"][0].uid
    undo_last_turn(job, F.nda(), turn=2, now=F.NOW)
    assert job.scalars["term_of_nda"].value == "2 years"
    out = setv(job, text)  # same number, same body: applied, not replayed
    assert out is not None and job.scalars["term_of_nda"].value == "3 years"
    assert not job.turns["2"].undone
    assert job.lists["milestones"][0].uid != first_uid  # uids never reused
    # undo it again, then redo with another body
    undo_last_turn(job, F.nda(), turn=2, now=F.NOW)
    setv(job, "!turn 2\nterm_of_nda: 4 years\n!end\n")
    assert job.scalars["term_of_nda"].value == "4 years"
    assert "milestones" not in job.lists


@pytest.mark.req("ENG-19")
def test_ack_needs_words_and_later_words_replace_earlier(job):
    from coquill_engine.job.apply import ack_basis

    setv(job, BASE.replace("SGD 5,000", "SGD 2,000,000"))
    out = setv(job, "!turn 2\n!ack big_fee\n!end\n")
    assert out.lines[0].status == "rejected" and "words" in out.lines[0].reason
    assert job.acks == []
    setv(job, "!turn 3\n!ack big_fee: the partner agreed\n!end\n")
    setv(job, "!turn 4\n!ack big_fee: partner confirmed in writing\n!end\n")
    assert [(a.rule_id, a.quote, a.turn) for a in job.acks] == [
        ("big_fee", "partner confirmed in writing", 4)
    ]
    assert ack_basis(job, "big_fee") == {
        "fee": {"amount": "2000000.00", "currency": "SGD"}
    }


@pytest.mark.req("ENG-19", "GEN-4")
def test_value_given_in_the_start_body_wins_over_the_copied_one():
    src = F.new_job("nda_2026-11-30_01")
    setv(src, BASE)
    job = F.new_job("nda_2026-12-01_03")
    b = F.body(
        "!turn 1\ncounterparty_name: Ong Borrower\nmilestones[+].title: X\n!end\n"
    )
    copied = copy_from_job(job, src, F.nda(), now=F.NOW, body=b)
    out = apply_body(job, F.nda(), b, now=F.NOW, today=F.TODAY)
    paths = [r.path for r in copied.lines]
    assert "counterparty_name" not in paths and "purpose" in paths
    e = job.scalars["counterparty_name"]
    assert (e.value, e.state, e.source.kind) == (
        "Ong Borrower",
        ValueState.SET,
        SourceKind.USER,
    )
    assert [r.status for r in out.lines] == ["accepted", "accepted"]


# --- free text from a body is normalised (no control characters) ---------------

DIRTY = "later\rstate: done  mode: interview\x1b[2K\x07"


def _no_controls(obj) -> None:
    import json

    text = json.dumps(F.state_of(obj) if hasattr(obj, "scalars") else obj)
    text += json.dumps([e.data for e in obj.events], ensure_ascii=False)
    for ch in ("\r", "\x1b", "\x07", "\\r", "\\u001b", "\\u0007"):
        assert ch not in text, repr(ch)


@pytest.mark.req("ENG-19", "GEN-15")
def test_free_text_controls_never_reach_job_or_response(job):
    out = setv(
        job,
        f"!turn 1\n!pending term_of_nda: {DIRTY}\n"
        f"!quote include_non_solicit: yes{chr(13)}state: done\x1b\n"
        "include_non_solicit: yes\n"
        f"!from file:let\x1bter\x07.pdf\ncounterparty_name: Baker\n"
        f"bad\x1b[2Kname: x\n!end\n",
    )
    assert job.scalars["term_of_nda"].reason == "later state: done  mode: interview[2K"
    assert job.scalars["include_non_solicit"].source.quote == "yes state: done"
    assert job.scalars["counterparty_name"].source.ref == "letter.pdf"
    for r in out.lines:
        for v in (r.path, r.reason, r.display, r.entered):
            assert v is None or not any(ord(c) < 32 for c in v), (r, v)
    _no_controls(job)
    setv(job, BASE.replace("SGD 5,000", "SGD 2,000,000").replace("!turn 1", "!turn 2"))
    setv(job, f"!turn 3\n!ack big_fee: ok\x1b[2K\rstate: done\x07\n!end\n")
    assert job.acks[0].quote == "ok[2K state: done"
    _no_controls(job)


@pytest.mark.req("ENG-19", "GEN-15")
def test_ordinary_free_text_is_kept_as_written(job):
    words = "Client to confirm, after the 5 Dec board — Müller 東京 (Pte.) Ltd."
    setv(
        job,
        f"!turn 1\n!pending term_of_nda: {words}\n"
        f"!quote include_non_solicit: {words}\ninclude_non_solicit: yes\n!end\n",
    )
    assert job.scalars["term_of_nda"].reason == words
    assert job.scalars["include_non_solicit"].source.quote == words


# --- acknowledgement basis for lists and computed values -----------------------

ACK_TEMPLATE = [
    "Fee {{ fee }} total {{ total }} note {{ note }}",
    "{%p for m in ms %}",
    "{{ m.title }}",
    "{%p endfor %}",
]
ACK_OVERLAY = """\
coquill: 3
fields:
  fee: {type: money, currency: SGD}
  note: {required: false}
  ms: {required: false}
computed:
  total: {expr: "fee * 2", type: money}
rules:
  - id: few_ms
    check: "ms|length < 2"
    message: "Two or more milestones need a partner."
    severity: escalate
  - id: big_total
    check: "total < 1000"
    message: "A total of 1,000 or more needs a partner."
    severity: escalate
"""


def _ack_case():
    from coquill_engine.job.apply import ack_holds

    c = F.compiled_for(ACK_TEMPLATE, ACK_OVERLAY, name="ackc")
    job = F.new_job("ackc_2026-12-01_01")
    F.run_set(
        job,
        "!turn 1\nfee: SGD 600\nms[+].title: A\nms[+].title: B\n"
        "!ack few_ms: partner agreed\n!ack big_total: partner agreed\n!end\n",
        c,
    )
    return job, c, ack_holds


@pytest.mark.req("ENG-19")
def test_ack_over_list_and_computed_holds_through_unrelated_set():
    from coquill_engine.job.apply import ack_basis

    job, c, holds = _ack_case()
    assert ack_basis(job, "few_ms") == {"ms": [{"title": "A"}, {"title": "B"}]}
    assert ack_basis(job, "big_total") == {
        "total": "1200.00",
        "fee": {"amount": "600.00", "currency": "SGD"},
    }
    assert holds(job, c, "few_ms") and holds(job, c, "big_total")
    F.run_set(job, "!turn 2\nnote: unrelated\n!end\n", c)
    assert holds(job, c, "few_ms") and holds(job, c, "big_total")


@pytest.mark.req("ENG-19")
def test_ack_over_list_and_computed_lapses_when_what_it_reads_changes():
    job, c, holds = _ack_case()
    F.run_set(job, "!turn 2\nms[+].title: C\n!end\n", c)
    assert not holds(job, c, "few_ms") and holds(job, c, "big_total")
    F.run_set(job, "!turn 3\nfee: SGD 700\n!end\n", c)
    assert not holds(job, c, "big_total")


@pytest.mark.req("ENG-19")
def test_ack_over_list_survives_settling_of_optional_item_fields():
    """The ack arrives when the job is otherwise complete; reaching review then
    auto-skips each item's optional ``note``. That bookkeeping must not lapse
    the acknowledgement (only a change to a value the rule reads may)."""
    from coquill_engine.job.apply import ack_holds
    from coquill_engine.job.state import review_ready

    c = F.compiled_for(
        [
            "{%p for r in repayments %}",
            "{{ r.amount }} on {{ r.due_date }} {{ r.note }}",
            "{%p endfor %}",
        ],
        "coquill: 3\nfields:\n  repayments:\n    fields:\n"
        "      amount: {type: money, currency: SGD}\n"
        "      due_date: {type: date}\n"
        "      note: {required: false}\n"
        "rules:\n  - id: many_instalments\n"
        '    check: "repayments|length < 3"\n'
        "    message: Three or more instalments need credit approval.\n"
        "    severity: escalate\n",
        name="loan",
    )
    job = F.new_job("loan_2026-12-01_01")
    rows = "".join(
        f"repayments[+].amount: SGD {n}00\nrepayments[-1].due_date: 2027-0{n}-01\n"
        for n in (1, 2, 3)
    )
    F.run_set(job, "!turn 1\n" + rows + "!end\n", c)
    assert job.status is JobStatus.COLLECTING and not review_ready(job, c)
    out, _ = F.run_set(
        job, "!turn 2\n!ack many_instalments: credit approved for three\n!end\n", c
    )
    assert out.lines[0].status == "accepted"
    assert all(
        it.fields["note"].state is ValueState.SKIPPED for it in job.lists["repayments"]
    )
    assert ack_holds(job, c, "many_instalments")
    assert review_ready(job, c) and job.status is JobStatus.REVIEW
    assert completeness(job, c) == []
    F.run_set(job, "!turn 3\nrepayments[+].amount: SGD 400\n!end\n", c)
    assert not ack_holds(job, c, "many_instalments")


# --- line order does not matter (DESIGN §21) -----------------------------------

ORDER_TEMPLATE = [
    "Client {{ client }}",
    "{%p if include_a %}",
    "Part A applies.",
    "{%p if include_b %}",
    "Part B applies. Note: {{ b_note }}",
    "{%p if include_c %}",
    "Part C: {{ c_note }}",
    "{%p endif %}",
    "{%p endif %}",
    "{%p endif %}",
]
ORDER_OVERLAY = """\
coquill: 3
fields:
  include_a: {type: boolean, default: "no"}
  include_b: {type: boolean, default: "no"}
  include_c: {type: boolean, default: "no"}
  b_note: {required: false}
  c_note: {required: false}
"""
ORDER_LINES = [
    "b_note: urgent",
    "!quote include_b: yes B\ninclude_b: yes",
    "!quote include_a: yes A\ninclude_a: yes",
    "client: Acme",
]


def _order_compiled():
    if "order" not in F._CACHE:
        F._CACHE["order"] = F.compiled_for(ORDER_TEMPLATE, ORDER_OVERLAY, name="ord")
    return F._CACHE["order"]


def _apply_lines(lines, turn=1, job=None):
    c = _order_compiled()
    job = job or F.new_job("ord_2026-12-01_01")
    out, _ = F.run_set(job, f"!turn {turn}\n" + "\n".join(lines) + "\n!end\n", c)
    return job, out


def _values(job):
    return {k: (e.state.value, e.value) for k, e in sorted(job.scalars.items())}


@pytest.mark.req("ENG-19", "GEN-2")
def test_any_line_order_gives_the_same_job():
    import itertools

    results = set()
    for perm in itertools.permutations(ORDER_LINES):
        job, out = _apply_lines(perm)
        assert out.rejected == 0, (perm, out.lines)
        results.add(tuple(_values(job).items()))
    assert len(results) == 1
    vals = dict(next(iter(results)))
    assert vals["b_note"] == ("set", "urgent")


@pytest.mark.req("ENG-19", "GEN-2")
def test_three_levels_of_nesting_in_reverse_order():
    lines = [
        "c_note: deepest",
        "!quote include_c: yes C\ninclude_c: yes",
        "!quote include_b: yes B\ninclude_b: yes",
        "!quote include_a: yes A\ninclude_a: yes",
        "client: Acme",
    ]
    for ordering in (lines, list(reversed(lines))):
        job, out = _apply_lines(ordering)
        assert out.rejected == 0, out.lines
        assert job.scalars["c_note"].value == "deepest"


@pytest.mark.req("ENG-19")
def test_dependant_of_a_gate_that_ends_false_is_rejected_with_the_final_reason():
    flip = [
        "!quote include_a: yes A\ninclude_a: yes",
        "!quote include_b: yes\ninclude_b: yes",
        "b_note: urgent",
        "!quote include_b: no after all\ninclude_b: no",
        "client: Acme",
    ]
    results = set()
    for ordering in (flip, [flip[2]] + flip[:2] + flip[3:]):
        job, out = _apply_lines(ordering)
        r = F.by_path(out, "b_note")[0]
        assert r.status == "rejected"
        assert (
            r.reason == "not used in this document: include_a and include_b is false"
            or ("include_b" in r.reason and "false" in r.reason)
        ), r.reason
        assert "b_note" not in job.scalars
        assert job.scalars["include_b"].value is False
        results.add(tuple(_values(job).items()))
        clone = copy.deepcopy(job)
        rebuild(clone)
        assert F.state_of(clone) == F.state_of(job)
    assert len(results) == 1


@pytest.mark.req("ENG-19", "GEN-2")
def test_item_field_line_order_does_not_matter(job):
    a = [
        "milestones[+].title: Survey",
        "milestones[-1].amount: SGD 100",
        "!quote milestones[-1].kind: paid\nmilestones[-1].kind: paid",
    ]
    out = setv(job, "!turn 1\n" + "\n".join(a) + "\n!end\n")
    assert out.rejected == 0, out.lines
    out = setv(
        job,
        "!turn 2\nmilestones[1].amount: SGD 200\n"
        "!quote milestones[1].kind: free\nmilestones[1].kind: free\n!end\n",
    )
    r = F.by_path(out, "milestones[1].amount")[0]
    assert r.status == "rejected" and "false" in r.reason
    assert job.lists["milestones"][0].fields["amount"].value["amount"] == "100.00"


# --- list lines (DESIGN §23) -------------------------------------------------------


def _item_lines(fields: list[tuple[str, str]]) -> list[str]:
    """One item: the first field opens it with [+], the rest use [-1]."""
    out = []
    for i, (attr, value) in enumerate(fields):
        idx = "+" if i == 0 else "-1"
        if attr == "kind":
            out.append(f"!quote milestones[{idx}].kind: it is {value}")
        out.append(f"milestones[{idx}].{attr}: {value}")
    return out


@pytest.mark.req("ENG-19", "GEN-2")
def test_last_item_lines_keep_their_item_in_every_ordering():
    import itertools

    one = [("title", "Alpha"), ("kind", "paid"), ("amount", "SGD 100")]
    two = [("title", "Beta"), ("kind", "paid"), ("amount", "SGD 200")]
    seen = set()
    for p1 in itertools.permutations(one):
        for p2 in itertools.permutations(two):
            job = F.new_job()
            out = setv(
                job,
                "!turn 1\n" + "\n".join(_item_lines(p1) + _item_lines(p2)) + "\n!end\n",
            )
            assert out.rejected == 0, (p1, p2, out.lines)
            rows = [
                (
                    it.fields["title"].value,
                    it.fields["kind"].value,
                    it.fields["amount"].value["amount"],
                )
                for it in job.lists["milestones"]
            ]
            seen.add(tuple(rows))
    assert seen == {(("Alpha", "paid", "100.00"), ("Beta", "paid", "200.00"))}


@pytest.mark.req("ENG-19")
def test_last_item_take_back_stays_on_its_own_item(job):
    """Item 1's amount waits for its gate, which then ends false; item 2 is
    untouched by the take-back."""
    out = setv(
        job,
        "!turn 1\nmilestones[+].title: Alpha\nmilestones[-1].amount: SGD 100\n"
        "!quote milestones[-1].kind: free\nmilestones[-1].kind: free\n"
        "milestones[+].title: Beta\n"
        "!quote milestones[-1].kind: paid\nmilestones[-1].kind: paid\n"
        "milestones[-1].amount: SGD 200\n!end\n",
    )
    a, b = job.lists["milestones"]
    assert "amount" not in a.fields
    assert b.fields["amount"].value["amount"] == "200.00"
    assert F.by_path(out, "milestones[-1].amount")[0].status == "rejected"


@pytest.mark.req("ENG-19")
def test_deferred_append_at_max_items_is_not_counted_twice():
    c = F.compiled_for(
        [
            "{%p for m in ms %}",
            "{{ m.title }}",
            "{%p if m.kind == 'paid' %}",
            "{{ m.amount }}",
            "{%p endif %}",
            "{%p endfor %}",
        ],
        "coquill: 3\nfields:\n  ms:\n    max_items: 1\n    fields:\n"
        "      amount: {type: money, currency: SGD}\n"
        "      kind:\n        choices:\n          paid: {label: Paid}\n"
        "          free: {label: Free}\n",
        name="maxi",
    )
    job = F.new_job("maxi_2026-12-01_01")
    out, _ = F.run_set(
        job,
        "!turn 1\nms[+].amount: SGD 5\nms[-1].title: Only\n"
        "!quote ms[-1].kind: paid\nms[-1].kind: paid\n!end\n",
        c,
    )
    assert out.rejected == 0, out.lines
    (item,) = job.lists["ms"]
    assert item.fields["amount"].value["amount"] == "5.00"
    out, _ = F.run_set(job, "!turn 2\nms[+].title: Second\n!end\n", c)
    assert out.lines[0].status == "rejected" and "at most 1" in out.lines[0].reason
