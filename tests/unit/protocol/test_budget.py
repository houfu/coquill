"""T2: no interview response exceeds the budget on an 80-field fixture; the
shrink steps of DESIGN.md §10.5 fire in order; what must never be dropped
survives; the review table is paged by one shared row-size function."""

from __future__ import annotations

import re

import pytest

from coquill_engine.protocol import budget as B
from coquill_engine.protocol.text import SHRINK_STEPS, format_text_traced
from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import (
    Footer,
    Progress,
    Response,
    ResumeCard,
    ReviewRow,
    ReviewTable,
    State,
)

CASES = {
    "nothing_filled": {},
    "everything_filled": {"filled": 80},
    "ten_rejected": {"rejected": 10},
    "nothing_filled_ten_rejected": {"rejected": 10, "accepted": 5},
    "many_confirm": {"confirms": 20, "accepted": 20},
    "long_help": {"long_help": True, "hidden": 30},
    "gate_opens_twenty": {"gate_fields": 20, "hidden": 20, "accepted": 10},
    "non_latin": {"accepted": 30, "value": "東京海上日動火災保険株式会社 ミュラー" * 3},
    # accepted values are filled values: a consistent worst case
    # a large card (as before the card cap) must not crowd out the index
    "big_card_nothing_filled": {"card_options": 30, "cards": 2},
    "worst_of_all": {
        "filled": 40,
        "rejected": 25,
        "confirms": 20,
        "accepted": 40,
        "gate_fields": 20,
        "hidden": 30,
        "long_help": True,
        "cards": 3,
        "value": "Müller & Söhne 東京 " * 10,
    },
}


def _never_dropped(resp: Response, text: str) -> None:
    lines = text.splitlines()
    assert lines[0].startswith("state: collecting  mode: interview  job: ")
    assert any(line.startswith("progress: ") for line in lines)
    assert lines[-1].startswith("next: !turn 5")
    assert "COQUILL_END_7Q3F" in lines[-1]
    confirms = [r for r in resp.lines if r.status == "confirm"]
    rejected = [r for r in resp.lines if r.status == "rejected"]
    shown_c = [x for x in lines if x.startswith("confirm: ") and "more" not in x]
    shown_r = [x for x in lines if x.startswith("rejected: ") and "more" not in x]
    assert len(shown_c) >= min(3, len(confirms))
    assert len(shown_r) >= min(3, len(rejected))
    if len(confirms) > len(shown_c):
        assert f"confirm: +{len(confirms) - len(shown_c)} more" in text
    if len(rejected) > len(shown_r):
        assert f"rejected: +{len(rejected) - len(shown_r)} more" in text
    for g in resp.gates:
        assert any(x.startswith(f"{g.kind}: ") for x in lines)
    # every reachable field is still accounted for: listed, or counted as filled
    index_line = next(x for x in lines if x.startswith("fields ("))
    listed = {
        re.split(r"[:=?~\-*\[{]", part.strip(), maxsplit=1)[0]
        for part in index_line.split(": ", 1)[1].split(" | ")
    }
    unfilled = [e.name for e in resp.index.entries if e.mark != "filled"]
    for name in unfilled:  # by exact name, not substring
        assert name in listed, name
    filled = len(resp.index.entries) - len(unfilled)
    listed_filled = sum(
        1 for e in resp.index.entries if e.mark == "filled" and e.name in index_line
    )
    if listed_filled < filled:
        assert f"+{filled - listed_filled} filled" in index_line


@pytest.mark.req("T2")
@pytest.mark.parametrize("case", sorted(CASES))
def test_80_field_interview_response_within_budget(build80, case):
    resp = build80(**CASES[case])
    text, steps = format_text_traced(resp)
    assert B.estimate_tokens(text) <= B.INTERVIEW_BUDGET, (case, steps)
    assert B.INTERVIEW_BUDGET < 1200  # margin under T2's 1,200
    assert "index_page" not in steps  # never drops a reachable field
    assert steps == list(SHRINK_STEPS[: len(steps)])
    _never_dropped(resp, text)


@pytest.mark.req("T2")
def test_reviewer_arithmetic_case_needs_shrinking(build80):
    """Nothing filled + ten rejected lines is over 1,100 before shrinking."""
    resp = build80(rejected=10)
    text0, _ = format_text_traced(resp, budget=10**6)
    assert B.estimate_tokens(text0) > B.INTERVIEW_BUDGET
    text, steps = format_text_traced(resp)
    assert steps and B.estimate_tokens(text) <= B.INTERVIEW_BUDGET


@pytest.mark.req("T2")
def test_every_step_fires_in_order_and_shrinks(build80):
    resp = build80(**CASES["worst_of_all"])
    sizes = []
    seen = []
    for limit in range(3000, 50, -25):
        text, steps = format_text_traced(resp, budget=limit)
        assert steps == list(SHRINK_STEPS[: len(steps)])
        seen.append(steps)
        sizes.append((len(steps), B.estimate_tokens(text)))
    deepest = max(seen, key=len)
    assert deepest == list(SHRINK_STEPS)  # all steps reached, in order
    # more steps never makes the text longer
    by_steps = {}
    for n, size in sizes:
        by_steps.setdefault(n, size)
    ordered = [by_steps[n] for n in sorted(by_steps)]
    assert ordered == sorted(ordered, reverse=True)


@pytest.mark.req("T2")
def test_each_step_has_its_documented_effect(build80, change):
    resp = build80(**CASES["worst_of_all"])
    full, _ = format_text_traced(resp, budget=10**6)

    def at(n):
        text = full
        for limit in range(B.estimate_tokens(full), 0, -1):
            text, steps = format_text_traced(resp, budget=limit)
            if len(steps) >= n:
                assert steps[:n] == list(SHRINK_STEPS[:n])
                return text
        raise AssertionError(n)

    long_value = "Müller & Söhne 東京 " * 10
    resp.changes = [change("consultant_signat_00", "Baker", long_value)]
    full, _ = format_text_traced(resp, budget=10**6)
    assert long_value[: B.ECHO_KEEP_CHARS] in full
    assert '"description":' in full
    t1 = at(1)  # drop_help
    assert long_value[: B.ECHO_KEEP_CHARS] not in t1
    assert long_value[: B.ECHO_PRESSED_CHARS] in t1
    assert "help: " not in t1 and '"description":' not in t1
    typed_filled = [e for e in resp.index.entries if e.mark == "filled" and e.type][0]
    assert f"{typed_filled.name}:{typed_filled.type}=" in t1
    t2 = at(2)  # drop_filled_types
    assert f"{typed_filled.name}:{typed_filled.type}" not in t2
    t3 = at(3)  # one_ask_one_card
    assert sum(1 for x in t3.splitlines() if x.startswith("ask: ")) == 1
    assert sum(1 for x in t3.splitlines() if x.startswith("card: ")) == 1
    t4a = at(4)
    assert "hidden: hidden_field_number_00, " in t4a and "(when" not in t4a
    t4b = at(5)
    assert "hidden: 30 fields behind gates" in t4b
    t5 = at(6)  # collapse_filled
    assert "+40 filled (status consulting_agreement_2026-11-29_01 lists them)" in t5
    t6 = at(7)  # drop_cards: a card never crowds out the index
    assert "card: " not in t6 and "ask: " in t6
    t7 = at(8)  # drop_all_types
    missing_typed = [e for e in resp.index.entries if e.mark != "filled" and e.type][0]
    assert f"{missing_typed.name}:" not in t7
    t8 = at(9)  # press_line_caps
    assert sum(1 for x in t8.splitlines() if x.startswith("rejected: line")) == 3
    assert "rejected: +22 more" in t8
    assert (
        sum(1 for x in t8.splitlines() if x.startswith("confirm: ") and "more" not in x)
        == 3
    )
    t9 = at(10)  # accepted_count
    assert "accepted: 40 values" in t9
    t10 = at(11)  # drop_asks
    assert "ask: " not in t10
    t11 = at(12)  # index_page: unfilled names cut only now, with a working pointer
    assert "--fields 1 lists them all)" in t11


@pytest.mark.req("T2")
def test_line_caps_apply_without_pressure(build80):
    resp = build80(rejected=12, confirms=9, n=10, asks=0, cards=0)
    text, steps = format_text_traced(resp)
    assert steps == []
    lines = text.splitlines()
    assert (
        sum(1 for x in lines if x.startswith("rejected: line")) == B.MAX_REJECTED_LISTED
    )
    assert "rejected: +2 more (status consulting_agreement_2026-11-29_01)" in text
    assert sum(1 for x in lines if x.startswith("confirm: ") and "more" not in x) == 8
    assert "confirm: +1 more" in text


# --- review table paging -----------------------------------------------------


def _rows(n, value="Baker & Finch Energy LLP", label="Counterparty name"):
    return [ReviewRow(f"f{i}", f"{label} {i}", value, "you") for i in range(n)]


@pytest.mark.req("T2", "GEN-4")
def test_row_tokens_matches_rendered_row():
    row = ReviewRow(
        "x", "Label | with pipe", "a\nb" + "z" * 400, "suggested by Claude", "confirm"
    )
    rendered = B.format_row(row.label, row.value, B.source_cell(row.source, row.flag))
    assert B.review_row_tokens(row) == B.estimate_tokens(rendered)
    assert "\\|" in rendered and "\n" not in rendered.rstrip("\n")
    assert "suggested by Claude, confirm" in rendered
    assert "(403 chars)" in rendered
    assert (
        B.source_cell("suggested by Claude, confirm", "confirm")
        == "suggested by Claude, confirm"
    )


@pytest.mark.req("T2", "GEN-4")
@pytest.mark.parametrize(
    "value",
    ["Baker & Finch Energy LLP", "東京海上日動火災保険株式会社 " * 12, "x" * 1000],
)
def test_paginate_rows_respects_row_budget(value):
    rows = _rows(80, value=value)
    pages = B.paginate_rows(rows)
    assert [r for p in pages for r in p] == rows  # order kept, nothing lost
    for page in pages:
        cost = sum(B.review_row_tokens(r) for r in page)
        assert cost <= B.TABLE_ROWS_BUDGET or len(page) == 1
    assert B.paginate_rows([]) == [[]]


@pytest.mark.req("T2", "GEN-4")
@pytest.mark.parametrize(
    "value", ["Baker & Finch Energy LLP", "東京海上日動火災保険株式会社 " * 12]
)
def test_review_page_response_within_budget(value):
    rows = _rows(80, value=value, label="Consultant signature date and place")
    pages = B.paginate_rows(rows)
    for i, page in enumerate(pages, 1):
        resp = Response(
            state=State.REVIEW,
            mode=Mode.INTERVIEW,
            command="set",
            job="consulting_agreement_2026-11-29_01",
            review=ReviewTable(rows=page, page=i, pages=len(pages)),
            progress=Progress(80, 80),
            footer=Footer(next_turn=9, terminator="COQUILL_END_7Q3F"),
        )
        text, steps = format_text_traced(resp)
        assert steps == []  # paging alone keeps it in budget
        assert B.estimate_tokens(text) <= B.TABLE_PAGE_BUDGET
        assert sum(
            1 for x in text.splitlines() if x.startswith("| ") and "Field" not in x
        ) == len(page)


@pytest.mark.req("T2")
def test_resume_card_budget(build80):
    resp = build80(filled=30, asks=0, cards=0)
    resp.command = "status"
    resp.payload = ResumeCard(
        template="Consulting Agreement v1.0.0",
        template_status="ready",
        unconfirmed=["effective_date"],
        last_events=["set 4 values", "opened 3", "set 1 value"],
        reminder=[
            "one set per user message with !turn",
            "relay the table as given; never draft the document yourself",
        ],
    )
    text, steps = format_text_traced(resp)
    assert B.estimate_tokens(text) <= B.RESUME_CARD_BUDGET
    assert "template: Consulting Agreement v1.0.0 (ready)" in text
    assert "progress: " in text and text.rstrip().splitlines()[-1].startswith("next: ")
    assert (
        "+30 filled" in text and "more fields" in text
    )  # last resort used, and says so


@pytest.mark.req("T2")
def test_estimator_is_bytes_over_three():
    assert B.estimate_tokens("abc") == 1
    assert B.estimate_tokens("abcd") == 2
    assert B.estimate_tokens("東") == 1  # 3 bytes
    assert B.truncate("a" * 81, 80, 60) == "a" * 60 + "… (81 chars)"
    assert B.truncate("short", 80) == "short"


@pytest.mark.req("T2")
def test_confirming_eighty_values_at_once(build80):
    """Replay finding: confirming 80 values in one set listed 80 accepted and
    80 changed lines. Every repeated line family is capped and pressed."""
    from coquill_engine.schema.response import Change, LineResult

    resp = build80(filled=80, asks=0, cards=0)
    resp.lines = [
        LineResult(i + 2, e.name, "accepted", "5 December 2026", "5/12")
        for i, e in enumerate(resp.index.entries)
    ]
    resp.changes = [
        Change(e.name, "5 December 2026 (to confirm)", "5 December 2026")
        for e in resp.index.entries
    ]
    text, steps = format_text_traced(resp)
    assert B.estimate_tokens(text) <= B.INTERVIEW_BUDGET, steps
    lines = text.splitlines()
    changed = [x for x in lines if x.startswith("changed: ") and "more" not in x]
    assert len(changed) <= B.MAX_CHANGED_LISTED
    assert "changed: +" in text
    assert "index_page" not in steps


@pytest.mark.req("T2", "ENG-21")
def test_status_list_capped_newest_first():
    from coquill_engine.schema.response import DamagedFile, JobSummary, StatusList

    jobs = [
        JobSummary(
            f"nda_2026-11-{(i % 28) + 1:02d}_{i:02d}",
            "nda",
            "collecting",
            "3/13",
            f"2026-11-{(i % 28) + 1:02d}T10:{i % 60:02d}:00Z",
        )
        for i in range(45)
    ]
    damaged = [
        DamagedFile(f"output/x_{i}/x_{i}.job.json", "not valid JSON") for i in range(20)
    ]
    resp = Response(
        State.INFO,
        Mode.INTERVIEW,
        "status",
        payload=StatusList(jobs=jobs, damaged=damaged),
    )
    text, steps = format_text_traced(resp)
    assert B.estimate_tokens(text) <= B.INTERVIEW_BUDGET
    opened = [
        x for x in text.splitlines() if x.startswith("open: ") and "more" not in x
    ]
    assert 1 <= len(opened) <= B.MAX_STATUS_LISTED
    newest = max(jobs, key=lambda j: j.last_activity)
    assert opened[0].startswith(f"open: {newest.job} ")
    assert f"open: +{45 - len(opened)} more" in text
    dmg = [
        x for x in text.splitlines() if x.startswith("damaged: ") and "more" not in x
    ]
    assert dmg and dmg[0] == "damaged: output/x_0/x_0.job.json: not valid JSON"
    assert "damaged: +" in text
