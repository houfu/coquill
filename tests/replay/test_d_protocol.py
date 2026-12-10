"""The interview protocol end to end (GEN-1, GEN-5, ``explain``, modes).

Every step is a fresh ``python -m coquill_engine`` process, as the skill runs
it. The model's side is reduced to what it is allowed to do: pass the user's
words to the engine in a body, and read the response. It loads no manifest,
evaluates no gate and writes no state: the gates below open and close in the
engine's responses, and the job file is only ever written by the engine.
"""

from __future__ import annotations

import json

import pytest

FULL_BODY = """\
!turn {turn}
client_name: Baker & Finch Energy LLP
provider_name: Acme Pte Ltd
!quote governing_law: let's go with Singapore law
governing_law: singapore
seat_city: Singapore
!quote include_confidentiality: no confidentiality clause, thanks
include_confidentiality: no
milestones[+].title: Site survey
milestones[-1].due_date: 5 Jan 2027
fee: 12000
!end
"""


def _job_file(root, job):
    return json.loads((root / "output" / job / f"{job}.job.json").read_text("utf-8"))


@pytest.mark.req("GEN-1", "T2")
def test_find_start_set_to_review_then_finish(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)

    found = eng("find", body="I need a services agreement for a client\n!end\n")
    assert found.state == "info"
    assert found.line("match") == "exact"
    assert "small" in found.line("candidate")

    started = eng(
        "start",
        "small",
        body="!from user\nclient_name: Baker & Finch Energy LLP\n!end\n",
    )
    job = started.job
    assert started.state == "collecting"
    assert started.line("accepted") == "client_name"
    assert started.next_turn == 2
    # the engine, not the model, says which fields are hidden behind which gate
    assert "seat_city (when governing_law == 'singapore')" in started.line("hidden")
    asks = started.lines("ask")
    assert 1 <= len(asks) <= 3 and "provider_name" in asks[0]

    # a gate set by the user opens its dependants in the engine's response
    r = eng(
        "set",
        job,
        body="!turn 2\n!quote governing_law: Singapore law\ngovering_law: singapore\n"
        "!quote governing_law: Singapore law\ngoverning_law: singapore\n!end\n",
        expect=4,
    )
    assert r.state == "collecting"
    assert r.lines("rejected")[0].startswith("line 3 govering_law: unknown field")
    assert "governing_law" in r.lines("rejected")[0]  # the suggestion
    assert r.lines("opened") == ["seat_city* (because governing_law = singapore)"]
    assert r.next_turn == 3

    r = eng(
        "set",
        job,
        body=FULL_BODY.format(turn=3),
        via="heredoc",
        terminator=started.terminator,
    )
    assert r.state == "review"
    assert r.line("progress") == "7/7 required"
    table = r.out.split("review (relay as given) page 1/1:\n", 1)[1]
    assert "| Client name | Baker & Finch Energy LLP | you |" in table
    assert "| Notes | not given | default, skipped |" in table
    assert json.loads(r.line("card"))["kind"] == "confirm"

    stored = _job_file(root, job)
    assert stored["status"] == "review"
    # the gate was recorded with the user's words of the turn that set it
    assert stored["scalars"]["governing_law"]["source"] == {
        "kind": "user",
        "ref": None,
        "quote": "Singapore law",
    }
    assert stored["scalars"]["fee"]["entered"] == "12000"
    assert stored["scalars"]["notes"]["state"] == "skipped"

    done = eng("finish", job, "--no-pdf")
    assert done.state == "done"
    assert any(o.startswith("docx ") for o in done.lines("outputs"))


@pytest.mark.req("GEN-5")
def test_find_confirms_inexact_stops_on_none_and_warns_on_non_ready(tmp_path, d_kit):
    root = d_kit.project(
        tmp_path, ("small", "big80", "spike1"), small={"status": "draft"}
    )
    eng = d_kit.Engine(root)

    exact = eng("find", body="request: Small Services Agreement\n!end\n", json=True)
    p = exact.data["payload"]
    assert p["match"] == "exact" and p["confirm"] is False
    assert p["candidates"][0]["pack"] == "small"
    assert p["candidates"][0]["status"] == "draft"  # the status travels with the match

    inexact = eng(
        "find", body="consultancy contract for a robotics client\n!end\n", json=True
    )
    p = inexact.data["payload"]
    assert p["match"] in ("probable", "weak") and p["confirm"] is True
    assert p["candidates"], p

    text = eng("find", body="consultancy contract for a robotics client\n!end\n")
    assert "(confirm with the user before starting)" in text.line("match")

    none = eng("find", body="a will and testament\n!end\n", json=True)
    assert none.data["payload"] == {
        "match": "none",
        "confirm": False,
        "candidates": [],
        "files": [],
    }
    stop = eng("find", body="a will and testament\n!end\n")
    assert stop.line("match") == "none"  # no "confirm with the user"
    # DESIGN.md §27.4: what the user handed over is used; otherwise stop
    assert stop.line("checks") == (
        "match fail: no template in templates/ matches this request. A template "
        "the user handed over (a file, or pasted text saved to a file): start "
        "<file>. An earlier document to reuse: adapt <file>. Neither: stop and "
        "tell the user (nothing to start)"
    )
    assert none.code == 0  # no match is an answer, not an error

    # a one-word pack name inside a sentence is an ordinary word, not a match
    word = eng("find", body="a small favour, I need a will\n!end\n", json=True)
    assert word.data["payload"]["match"] != "exact"
    assert word.data["payload"]["confirm"] is True
    bare = eng("find", body="small\n!end\n", json=True)
    assert bare.data["payload"]["match"] == "exact"

    # the argument form is accepted when there is no body (DESIGN.md §15 item 7)
    arg = eng("find", "eighty field schedule", json=True)
    assert arg.data["payload"]["match"] == "exact"
    assert arg.data["payload"]["candidates"][0]["pack"] == "big80"

    # find offers a non-ready pack only with the warning
    warned = eng("find", body="services agreement\n!end\n")
    assert warned.lines("warning")[0] == (
        "PCK007: small is draft, not ready: it has not been approved, "
        "or changed after approval."
    )  # one per candidate that is not ready

    # a ready pack starts without a warning; a draft one carries PCK007
    ready = eng("start", "big80")
    assert ready.lines("warning") == []
    draft = eng("start", "small")
    assert draft.lines("warning") == [
        "PCK007: small is draft, not ready: it has not been approved, "
        "or changed after approval."
    ]
    spike = eng("start", "consulting_agreement", json=True)
    codes = [f["code"] for f in spike.data["findings"]]
    assert "PCK007" in codes
    assert spike.data["findings"][codes.index("PCK007")]["severity"] == "warning"


@pytest.mark.req("GEN-1")
def test_explain_gives_help_and_clause_never_advice(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job

    gate = eng("explain", job, "governing_law")
    assert gate.state == "collecting"
    assert gate.line("field") == "governing_law (Governing law)"
    assert gate.line("help").startswith("Decides where disputes are resolved")
    assert (
        gate.line("clause")
        == "controls: Disputes go to arbitration seated in [Seat city]."
    )
    assert (
        gate.line("choices")
        == "singapore (Singapore) | england (England) | other (Something else)"
    )

    dep = eng("explain", job, "english_court", json=True)
    p = dep.data["payload"]
    assert p["clause"] == "Disputes go to the courts of [English court]."
    assert (
        p["shown_when"]
        == 'Governing law is not "singapore" and Governing law is "england"'
    )

    whole = eng("explain", job, "milestones")
    assert whole.line("field") == "milestones (Milestone)"
    assert whole.line("help") == (
        "Each item has: title (text, required); due_date (date, required). "
        "at least 1 item(s). Add an item with one line per field: "
        "milestones[+].title: <value> then milestones[-1].due_date: <value>."
    )
    # the form it gives records a whole item from one message
    r = eng(
        "set",
        job,
        body="!turn 2\nmilestones[+].title: Survey\nmilestones[-1].due_date: 1 March 2027\n!end\n",
    )
    assert r.line("rejected") is None and r.code == 0

    item = eng("explain", job, "milestones[1].due_date")
    assert item.line("clause") == "Milestone: [Title] due [Due date]"

    # the author's words only: nothing ranks or recommends an option
    for r in (gate, item):
        low = r.out.lower()
        for word in ("recommend", "should choose", "best option", "advise", "suggest"):
            assert word not in low

    missing = eng("explain", job, "governing_lw", expect=6)
    assert missing.line("error").startswith("E_FIELD_NOT_FOUND")
    assert "governing_law" in missing.line("hint")


@pytest.mark.req("ENG-19")
def test_interview_commands_refuse_an_authoring_identifier(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    for args in (
        ("set", "author/small"),
        ("status", "author/small"),
        ("explain", "author/small", "client_name"),
        ("undo", "author/small"),
        ("cancel", "author/small"),
        ("skip", "author/small", "notes"),
        ("reopen", "author/small"),
        ("start", "author/small"),
    ):
        body = "!turn 1\n!end\n" if args[0] == "set" else None
        r = eng(*args, body=body, expect=7)
        assert r.state == "error"
        assert r.line("error").startswith("E_MODE")
        assert "author" in (r.line("hint") or "")


@pytest.mark.req("GEN-1")
def test_every_response_names_state_and_mode(tmp_path, d_kit):
    """Line 1 of every response is the state from the closed set and the mode
    (checked for every call by the kit); here, one of each state."""
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    review = eng("set", job, body=FULL_BODY.format(turn=2))
    cancelled = eng("cancel", job)
    info = eng("status")
    error = eng("set", job, body="!turn 3\nfee: 1\n!end\n", expect=12)
    firsts = [c.out.splitlines()[0] for c in eng.calls]
    assert firsts[0] == f"state: collecting  mode: interview  job: {job}"
    assert review.out.startswith(f"state: review  mode: interview  job: {job}\n")
    assert cancelled.out.startswith(f"state: cancelled  mode: interview  job: {job}\n")
    assert info.out.startswith("state: info  mode: interview\n")
    assert error.out.startswith("state: error  mode: interview\n")


def _spike1_lines(answers: dict, keys: list[str]) -> list[str]:
    out = []
    for k in keys:
        v = answers[k]
        if isinstance(v, bool):
            out += [f"!quote {k}: yes, include it", f"{k}: {'yes' if v else 'no'}"]
        elif isinstance(v, list):
            for row in v:
                first = True
                for attr, x in row.items():
                    idx = "+" if first else "-1"
                    out.append(f"{k}[{idx}].{attr}: {x}")
                    first = False
        else:
            out.append(f"{k}: {v}")
    return out


@pytest.mark.req("GEN-1")
def test_consulting_agreement_interview(tmp_path, d_kit):
    """The spike 1 consulting agreement (21 fields, a list of three items, a
    boolean gate over four bank fields), interviewed in three messages."""
    root = d_kit.project(tmp_path, ("spike1", "small"))
    eng = d_kit.Engine(root)
    answers = d_kit.spike1_answers()
    keys = list(answers)
    found = eng("find", body="a consulting agreement for a robotics client\n!end\n")
    assert found.line("match") == "exact"
    assert "consulting_agreement" in found.line("candidate")
    first = "!from user\n" + "\n".join(_spike1_lines(answers, keys[:8])) + "\n!end\n"
    s = eng("start", "consulting_agreement", body=first, via="file")
    job = s.job
    assert s.state == "collecting" and s.code == 0
    assert "bank_name (when include_bank_details)" in s.line("hidden")
    second = "!turn 2\n" + "\n".join(_spike1_lines(answers, keys[8:12])) + "\n!end\n"
    r = eng("set", job, body=second, via="heredoc", terminator=s.terminator)
    assert r.line("opened").startswith("bank_name*")
    assert r.state == "collecting"
    third = "!turn 3\n" + "\n".join(_spike1_lines(answers, keys[12:])) + "\n!end\n"
    r = eng("set", job, body=third)
    assert r.state == "review", r.out
    assert "| Compensation amount | SGD 48,000.00 | you |" in r.out
    done = eng("finish", job, "--no-pdf")
    assert done.state == "done"
    txt = (root / "output" / job / f"{job}.txt").read_text("utf-8")
    assert "Merlion Robotics Pte. Ltd." in txt and "DBS Bank Ltd" in txt
