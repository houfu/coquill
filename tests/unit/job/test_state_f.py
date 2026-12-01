"""Derived interview state: index, hidden, asks, cards, progress and the
confirmation table (GEN-3, GEN-4, GEN-17)."""

from __future__ import annotations

import pytest
import test_apply_fixtures as F

from coquill_engine.job.state import review_table, view
from coquill_engine.protocol import budget
from coquill_engine.protocol.text import card_plain, format_text
from coquill_engine.schema.common import Mode
from coquill_engine.schema.job import JobStatus
from coquill_engine.schema.response import Footer, Response, State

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


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", F.NOW)


@pytest.fixture
def job():
    return F.new_job()


def v(job):
    return view(job, F.nda(), today=F.TODAY)


@pytest.mark.req("GEN-3", "ENG-19")
def test_fresh_job_index_hidden_asks_cards(job):
    st = v(job)
    assert st.status is JobStatus.COLLECTING
    marks = {e.name: (e.type, e.mark, e.required) for e in st.index.entries}
    assert marks["effective_date"] == ("date", "filled", True)  # author default
    assert marks["counterparty_name"] == ("", "missing", True)
    assert marks["notes"] == ("blk", "optional", False)
    assert marks["milestones"][1] == "optional"
    assert "seat_city" not in marks
    assert [(h.name, h.gate) for h in st.hidden] == [
        ("seat_city", "governing_law == 'singapore'"),
        ("contact_person", "not include_non_solicit"),
    ]
    assert [a.field for a in st.asks] == [
        "counterparty_name",
        "counterparty_address",
        "purpose",
    ]
    assert st.progress.required_total == 8 and st.progress.required_filled == 1


@pytest.mark.req("GEN-3")
def test_closed_questions_get_cards_with_the_same_information_in_plain_chat(job):
    F.run_set(
        job,
        "!turn 1\ncounterparty_name: A\ncounterparty_address: B\npurpose: C\n!end\n",
    )
    st = v(job)
    assert [a.field for a in st.asks][:2] == ["governing_law", "include_non_solicit"]
    choice = next(c for c in st.cards if c.kind == "choice")
    assert choice.field == "governing_law"
    assert [(o.label, o.value) for o in choice.options] == [
        ("Singapore", "singapore"),
        ("England", "england"),
    ]
    assert st.asks[0].choices == ["singapore", "england"]
    plain = card_plain(choice)
    assert "Singapore" in plain and "England" in plain
    yesno = next(c for c in st.cards if c.kind == "yesno")
    assert [o.value for o in yesno.options] == ["yes", "no"]
    assert "Yes" in card_plain(yesno) and "No" in card_plain(yesno)


@pytest.mark.req("GEN-3")
def test_add_another_card_after_an_item_is_added(job):
    F.run_set(
        job,
        "!turn 1\nmilestones[+].title: Survey\nmilestones[-1].due_date: 2026-12-05\n"
        "!quote milestones[-1].kind: free\nmilestones[-1].kind: free\n!end\n",
    )
    st = v(job)
    cards = [c for c in st.cards if c.kind == "add_another"]
    assert [c.field for c in cards] == ["milestones"]
    assert {o.value for o in cards[0].options} == {"yes", "no"}
    F.run_set(job, "!turn 2\nfee: 1000\n!end\n")
    assert not [c for c in v(job).cards if c.kind == "add_another"]


@pytest.mark.req("GEN-4", "GEN-17")
def test_review_table_lists_every_value_with_its_source(job):
    F.run_set(job, BASE)
    F.run_set(
        job,
        "!turn 2\n!from tool:crm\ncounterparty_address: 2 Shenton Way\n"
        "!from file:letter.pdf\nterm_of_nda: 3 years\n"
        "!from suggested\npurpose: |\n  A long\n  purpose\n!end\n",
    )
    st = v(job)
    assert st.status is JobStatus.COLLECTING  # unconfirmed values block review
    t = review_table(job, F.nda())
    rows = {r.field: (r.value, r.source, r.flag) for r in t.rows}
    assert rows["counterparty_name"] == ("Baker & Finch Energy LLP", "you", "")
    assert rows["counterparty_address"] == (
        "2 Shenton Way",
        "supplied by another tool (crm)",
        "confirm",
    )
    assert rows["term_of_nda"] == ("3 years", "from letter.pdf", "")
    assert rows["purpose"] == ("A long\npurpose", "suggested by Claude", "confirm")
    assert rows["effective_date"] == ("1 December 2026", "default", "")
    assert rows["notes"][0] == "not given"
    assert "contact_person" not in rows  # closed: excluded
    reachable = [e.name for e in st.index.entries]
    assert set(rows) == set(reachable)
    cell = budget.source_cell(*rows["counterparty_address"][1:])
    assert cell == "supplied by another tool (crm), confirm"


@pytest.mark.req("GEN-4")
def test_review_state_confirm_card_and_changed_only_after_a_correction(job):
    F.run_set(job, BASE)
    st = v(job)
    assert st.status is JobStatus.REVIEW
    assert st.review is not None and not st.review.changed_only
    assert [c.kind for c in st.cards] == ["confirm"]
    assert st.asks == [] and st.progress.required_filled == st.progress.required_total
    F.run_set(job, "!turn 2\nterm_of_nda: 3 years\n!end\n")
    st = v(job)
    assert st.review.changed_only
    assert [(r.field, r.value, r.flag) for r in st.review.rows] == [
        ("term_of_nda", "3 years", "changed")
    ]
    full = review_table(job, F.nda())
    assert len(full.rows) > 5 and not full.changed_only


@pytest.mark.req("GEN-4", "ENG-19")
def test_escalation_shows_as_rule_and_blocks_review(job):
    F.run_set(job, BASE.replace("SGD 5,000", "SGD 2,000,000"))
    st = v(job)
    assert st.status is JobStatus.COLLECTING
    assert {f.code for f in st.rules} == {"RUL001", "RUL002"}


@pytest.mark.req("GEN-4")
def test_large_table_is_paged_within_budget(monkeypatch):
    names = [f"party_{i:02d}_name" for i in range(80)]
    c = F.compiled_for([f"{{{{ {n} }}}}" for n in names], name="big")
    job = F.new_job("big_2026-12-01_01")
    lines = "".join(f"{n}: {'Long value ' * 8}{i}\n" for i, n in enumerate(names))
    F.run_set(job, "!turn 1\n" + lines + "!end\n", c)
    st = view(job, c, today=F.TODAY)
    assert st.status is JobStatus.REVIEW
    t1 = st.review
    assert t1.pages >= 2
    seen = []
    for p in range(1, t1.pages + 1):
        t = review_table(job, c, page=p)
        assert (
            sum(budget.review_row_tokens(r) for r in t.rows) <= budget.TABLE_ROWS_BUDGET
        )
        seen += [r.field for r in t.rows]
    assert seen == names  # every value, in order, once
    resp = Response(
        state=State.REVIEW,
        mode=Mode.INTERVIEW,
        command="set",
        job=job.job_id,
        index=st.index,
        cards=st.cards,
        progress=st.progress,
        review=t1,
        footer=Footer(2, job.terminator),
    )
    text = format_text(resp)
    assert budget.estimate_tokens(text) <= budget.TABLE_PAGE_BUDGET
    assert f"more: status {job.job_id} --table 2" in text


@pytest.mark.req("GEN-2", "ENG-19")
def test_collecting_response_formats_within_budget(job):
    from coquill_engine.job import turns

    F.run_set(job, BASE)
    out, _ = F.run_set(
        job,
        "!turn 2\n!quote governing_law: English law after all\n"
        "governing_law: england\ncounterparty_adress: x\n"
        "!from suggested\nterm_of_nda: 3 years\n!end\n",
    )
    st = v(job)
    resp = Response(
        state=State(st.status.value),
        mode=Mode.INTERVIEW,
        command="set",
        job=job.job_id,
        lines=out.lines,
        changes=out.changes,
        gates=out.gates,
        index=st.index,
        hidden=st.hidden,
        asks=st.asks,
        cards=st.cards,
        progress=st.progress,
        findings=st.rules,
        footer=Footer(turns.next_turn(job), job.terminator),
    )
    text = format_text(resp)
    assert text.startswith(f"state: collecting  mode: interview  job: {job.job_id}")
    assert 'confirm: term_of_nda "3 years"' in text
    assert "rejected: line 4 counterparty_adress: unknown field; did you mean" in text
    assert "changed: governing_law singapore -> england" in text
    assert "opened: contact_person* (because include_non_solicit" not in text
    assert "closed: seat_city (because governing_law = england)" in text
    assert "next: !turn 3" in text
    assert budget.estimate_tokens(text) <= budget.INTERVIEW_BUDGET


def _gate_case(paragraphs, overlay, body, name):
    c = F.compiled_for(paragraphs, overlay, name=name)
    job = F.new_job(f"{name}_2026-12-01_01")
    F.run_set(job, body, c)
    return job, c, view(job, c, today=F.TODAY)


@pytest.mark.req("GEN-4", "ENG-19")
def test_field_behind_unanswered_optional_gate_is_asked_not_left_hidden():
    job, c, st = _gate_case(
        ["Name {{ name }}", "{%p if not optb %}", "{{ nv }}", "{%p endif %}"],
        "coquill: 3\nfields:\n  optb: {type: boolean, required: false}\n",
        "!turn 1\nname: X\n!end\n",
        "optb",
    )
    assert job.scalars["optb"].state.value == "skipped"  # auto-skipped
    assert st.status is JobStatus.COLLECTING
    assert ("nv", "missing") in [(e.name, e.mark) for e in st.index.entries]
    assert [h.name for h in st.hidden] == []
    assert [a.field for a in st.asks] == ["nv"]
    F.run_set(job, "!turn 2\nnv: given\n!end\n", c)
    assert view(job, c, today=F.TODAY).status is JobStatus.REVIEW


@pytest.mark.req("GEN-4", "ENG-19")
@pytest.mark.parametrize(
    "gate, needed",
    [("seat != 'icc'", False), ("seat == 'icc'", False), ("not seat == 'icc'", True)],
    ids=["ne", "eq", "not-eq"],
)
def test_field_behind_unanswered_optional_choice_gate_is_asked(gate, needed):
    """Every comparison with a skipped value is false. So when the optional
    choice is auto-skipped, ``!=`` and ``==`` gates close (the document
    provably does not print the field) and ``not ==`` opens it (asked).
    Either way the interview and ``completeness`` agree: never hidden."""
    from coquill_engine.render.checks import completeness
    from coquill_engine.render.context import resolve

    job, c, st = _gate_case(
        ["Name {{ name }}", "{%p if " + gate + " %}", "{{ nv }}", "{%p endif %}"],
        "coquill: 3\nfields:\n  seat:\n    required: false\n    choices:\n"
        "      icc: {label: ICC}\n      siac: {label: SIAC}\n",
        "!turn 1\nname: X\n!end\n",
        "optc",
    )
    assert job.scalars["seat"].state.value == "skipped"
    assert [h.name for h in st.hidden] == []
    gaps = [g.field for g in completeness(job, c)]
    reach = resolve(job, c, mode="gate").reach["nv"]
    if needed:
        assert reach == "true" and gaps == ["nv"]
        assert st.status is JobStatus.COLLECTING
        assert [a.field for a in st.asks] == ["nv"]
    else:
        assert reach == "false" and gaps == []
        assert st.status is JobStatus.REVIEW


@pytest.mark.req("GEN-4", "ENG-19")
def test_item_field_behind_unanswered_optional_item_gate_is_asked():
    job, c, st = _gate_case(
        [
            "{%p for m in ms %}",
            "{{ m.title }}",
            "{%p if not m.flag %}",
            "{{ m.nv }}",
            "{%p endif %}",
            "{%p endfor %}",
        ],
        "coquill: 3\nfields:\n  ms:\n    fields:\n"
        "      flag: {type: boolean, required: false}\n",
        "!turn 1\nms[+].title: A\n!end\n",
        "opti",
    )
    assert st.status is JobStatus.COLLECTING
    assert "ms[1].nv" in [a.field for a in st.asks]
