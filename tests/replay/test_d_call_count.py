"""T4a: "The protocol needs at most one engine call per user message, plus
two." T2 in real use: every response of every conversation is within the
budget (the kit asserts it on each call with the formatter's estimator).

Each scripted conversation is a list of user messages; under each message are
the engine calls the interviewer makes for it, following the skill's rules
(one ``set`` per message carrying a value, ``explain`` for a question about a
field, ``find`` + ``start`` for the opening request, ``status`` to re-orient
after a break, ``status --table N`` for a further page of the table,
``finish`` on "create it"). The count per message and the total are asserted.
"""

from __future__ import annotations

import pytest


class Talk:
    def __init__(self, eng):
        self.eng = eng
        self.marks: list[tuple[str, int]] = []

    def says(self, text: str) -> None:
        self.marks.append((text, len(self.eng.calls)))

    def per_message(self) -> list[int]:
        ends = [m[1] for m in self.marks[1:]] + [len(self.eng.calls)]
        return [e - m[1] for m, e in zip(self.marks, ends)]

    def check(self, expected: list[int]) -> None:
        got = self.per_message()
        assert got == expected, got
        assert sum(got) <= len(self.marks) + 2, (sum(got), len(self.marks))
        for call in self.eng.calls:  # T2, re-stated: every response measured
            assert call.tokens <= 1100


def body(turn: int, *lines: str) -> str:
    return f"!turn {turn}\n" + "\n".join(lines) + "\n!end\n"


def finish(eng, job):
    r = eng("finish", job, "--no-pdf")
    assert r.state == "done", r.out
    return r


@pytest.mark.req("T4a", "T2", "GEN-1")
def test_answers_in_order(tmp_path, d_kit):
    eng = d_kit.Engine(d_kit.project(tmp_path, ("small",)))
    t = Talk(eng)
    t.says("I need a services agreement")
    assert (
        eng("find", body="I need a services agreement\n!end\n").line("match") == "exact"
    )
    job = eng("start", "small").job
    t.says("The client is Baker & Finch Energy LLP")
    eng("set", job, body=body(2, "client_name: Baker & Finch Energy LLP"))
    t.says("Acme Pte Ltd provides the services")
    eng("set", job, body=body(3, "provider_name: Acme Pte Ltd"))
    t.says("Singapore law")
    r = eng(
        "set",
        job,
        body=body(4, "!quote governing_law: Singapore law", "governing_law: singapore"),
    )
    assert "seat_city" in r.line("opened")
    t.says("Seat in Singapore")
    eng("set", job, body=body(5, "seat_city: Singapore"))
    t.says("No confidentiality clause")
    eng(
        "set",
        job,
        body=body(
            6,
            "!quote include_confidentiality: No confidentiality clause",
            "include_confidentiality: no",
        ),
    )
    t.says("One milestone: site survey by 5 January 2027")
    r = eng(
        "set",
        job,
        body=body(
            7,
            "milestones[+].title: Site survey",
            "milestones[-1].due_date: 5 January 2027",
        ),
    )
    assert '"kind":"add_another"' in r.out
    t.says("That's all")  # answers the add-another card: no value, no call
    t.says("The fee is S$12,000")
    r = eng("set", job, body=body(8, "fee: 12000"))
    assert r.state == "review"
    t.says("Create it")
    finish(eng, job)
    t.check([2, 1, 1, 1, 1, 1, 1, 0, 1, 1])


@pytest.mark.req("T4a", "T2")
def test_answers_out_of_order_and_several_per_message(tmp_path, d_kit):
    eng = d_kit.Engine(d_kit.project(tmp_path, ("small",)))
    t = Talk(eng)
    t.says("Services agreement please; fee 9,000, one milestone: kickoff on 2 Feb 2027")
    eng("find", body="services agreement\n!end\n")
    job = eng(
        "start",
        "small",
        body="!from user\nfee: 9000\nmilestones[+].title: Kickoff\nmilestones[-1].due_date: 2 Feb 2027\n!end\n",
    ).job
    t.says("English law, High Court in London; confidentiality for 5 years")
    r = eng(
        "set",
        job,
        body=body(
            2,
            "english_court: High Court, London",  # dependant before its gate: retried
            "!quote governing_law: English law",
            "governing_law: england",
            "!quote include_confidentiality: confidentiality for 5 years",
            "include_confidentiality: yes",
            "confidentiality_years: 5",
        ),
    )
    assert r.line("rejected") is None
    t.says("Parties: Baker & Finch for Acme Pte Ltd")
    r = eng(
        "set",
        job,
        body=body(3, "client_name: Baker & Finch", "provider_name: Acme Pte Ltd"),
    )
    assert r.state == "review"
    t.says("Go ahead")
    finish(eng, job)
    t.check([2, 1, 1, 1])


@pytest.mark.req("T4a", "T2")
def test_everything_in_the_opening_message(tmp_path, d_kit):
    eng = d_kit.Engine(d_kit.project(tmp_path, ("small",)))
    t = Talk(eng)
    t.says(
        "Services agreement: Baker & Finch and Acme, Singapore law seated in Singapore, ..."
    )
    eng("find", body="services agreement\n!end\n")
    r = eng(
        "start",
        "small",
        body="!from user\nclient_name: Baker & Finch\nprovider_name: Acme Pte Ltd\n"
        "!quote governing_law: Singapore law\ngoverning_law: singapore\nseat_city: Singapore\n"
        "!quote include_confidentiality: no confidentiality\ninclude_confidentiality: no\n"
        "milestones[+].title: Survey\nmilestones[-1].due_date: 1 Mar 2027\nfee: 100\n!end\n",
    )
    assert r.state == "review"
    t.says("Create it")
    finish(eng, r.job)
    t.check([2, 1])


@pytest.mark.req("T4a", "T2")
def test_question_pending_and_correction(tmp_path, d_kit):
    eng = d_kit.Engine(d_kit.project(tmp_path, ("small",)))
    t = Talk(eng)
    t.says("Services agreement for Baker & Finch")
    eng("find", body="services agreement\n!end\n")
    job = eng(
        "start", "small", body="!from user\nclient_name: Baker & Finch\n!end\n"
    ).job
    t.says("What does the governing law change?")
    r = eng("explain", job, "governing_law")
    assert r.line("help")
    t.says("Singapore then, seated in Singapore; I don't know the fee yet")
    eng(
        "set",
        job,
        body=body(
            2,
            "!quote governing_law: Singapore then",
            "governing_law: singapore",
            "seat_city: Singapore",
            "!pending fee: client to confirm",
        ),
    )
    t.says("Provider is Acme; no confidentiality; milestone Survey on 1 March 2027")
    r = eng("set", job, body=body(3, *REST))
    assert r.state == "collecting" and "1 pending" in r.line("progress")
    t.says("The fee is 7,500")
    r = eng("set", job, body=body(4, "fee: 7500"))
    assert r.state == "review"
    t.says("Actually make the fee 8,000")
    r = eng("set", job, body=body(5, "fee: 8000"))
    assert r.state == "review" and "changed rows" in r.out
    assert r.lines("changed") == ["fee SGD 7,500.00 -> SGD 8,000.00"]
    t.says("Create it")
    finish(eng, job)
    t.check([2, 1, 1, 1, 1, 1, 1])


REST = (
    "provider_name: Acme",
    "!quote include_confidentiality: no confidentiality",
    "include_confidentiality: no",
    "milestones[+].title: Survey",
    "milestones[-1].due_date: 1 March 2027",
)


@pytest.mark.req("T4a", "T2", "GEN-7")
def test_resume_in_a_later_session(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    first = d_kit.Engine(root)
    job = first(
        "start", "small", body="!from user\nclient_name: Baker & Finch\n!end\n"
    ).job
    first(
        "set",
        job,
        body=body(
            2,
            "!quote governing_law: Singapore",
            "governing_law: singapore",
            "seat_city: Singapore",
            *REST,
        ),
    )
    # a new session: the model has nothing but the skill and the engine
    eng = d_kit.Engine(root, now="2026-12-02T01:00:00Z")
    t = Talk(eng)
    t.says("Can we finish my services agreement? The fee is 7,500")
    listing = eng("status")
    assert listing.lines("open")[0].startswith(job)
    card = eng("status", job)
    r = eng("set", job, body=body(card.next_turn, "fee: 7500"))
    assert r.state == "review"
    t.says("Create it")
    finish(eng, job)
    t.check([3, 1])


@pytest.mark.req("T4a", "T2")
def test_eighty_fields_with_a_two_page_table(tmp_path, d_kit):
    eng = d_kit.Engine(d_kit.project(tmp_path, ("big80",)))
    t = Talk(eng)
    t.says("I need the eighty field schedule")
    eng("find", body="eighty field schedule\n!end\n")
    s = eng("start", "big80")
    job = s.job
    names = d_kit.big_names()
    turn = 2
    for chunk in range(8):
        t.says(f"answers {chunk * 10 + 1} to {chunk * 10 + 10}")
        lines = [
            f"{n}: {d_kit.big_value(n, i)}"
            for i, n in enumerate(names[chunk * 10 : chunk * 10 + 10], chunk * 10 + 1)
        ]
        r = eng("set", job, body=body(turn, *lines))
        turn += 1
    assert r.state == "review"
    assert "page 1/2:" in r.out
    second = eng("status", job, "--table", "2")  # same message: the rest of the table
    assert "page 2/2:" in second.out
    t.says("Create it")
    finish(eng, job)
    t.check([2] + [1] * 7 + [2, 1])
