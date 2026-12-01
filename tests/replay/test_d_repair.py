"""Repair commands and retries (ENG-19): a retried ``set`` (replayed, or a
conflict), a retried ``start``, ``undo`` (and a retried ``undo --turn N``),
``skip``, ``cancel``, ``reopen``, ``start --from-job`` and the resume card,
plus the transports: a quoted here-document under ``/bin/bash`` carrying
``&``, ``$HOME``, quotes, a backslash and non-Latin text; an ``--in`` file
with an 11,000-character value; a bare terminator line inside a
here-document (refused, nothing applied)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

FULL = """\
!turn {turn}
client_name: Baker & Finch Energy LLP
provider_name: Acme Pte Ltd
!quote governing_law: Singapore law
governing_law: singapore
seat_city: Singapore
!quote include_confidentiality: no confidentiality clause
include_confidentiality: no
milestones[+].title: Site survey
milestones[-1].due_date: 5 Jan 2027
fee: 12000
!end
"""


def stored(root, job):
    return json.loads((root / "output" / job / f"{job}.job.json").read_text("utf-8"))


def values(root, job):
    s = stored(root, job)
    out = {k: (v["value"], v["state"]) for k, v in s["scalars"].items()}
    for name, rows in s["lists"].items():
        for i, item in enumerate(rows, 1):
            for attr, v in item["fields"].items():
                out[f"{name}[{i}].{attr}"] = (v["value"], v["state"])
    return out


@pytest.mark.req("ENG-19")
def test_retried_set_is_replayed_and_a_different_body_conflicts(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    body = "!turn 2\nclient_name: Baker & Finch\nfee: lots\nmilestones[+].title: Survey\n!end\n"
    first = eng("set", job, body=body, expect=4)  # fee rejected: PARTIAL
    before = stored(root, job)

    again = eng("set", job, body=body, expect=4)  # same exit code as first returned
    assert again.line("replayed") == "same turn sent again; no changes applied"
    assert (
        again.out.replace("replayed: same turn sent again; no changes applied\n", "")
        == first.out
    )
    after = stored(root, job)
    assert after["events"] == before["events"]  # nothing applied twice
    assert len(after["lists"]["milestones"]) == 1  # [+] did not append again

    replay_json = eng("set", job, body=body, expect=4, json=True)
    assert replay_json.data["replayed"] is True and replay_json.data["exit_code"] == 4

    other = eng("set", job, body="!turn 2\nclient_name: Someone Else\n!end\n", expect=5)
    assert other.line("error").startswith("E_TURN_CONFLICT: turn 2 was already sent")
    assert other.line("hint") == "a new user message is a new turn: use !turn 3"
    assert stored(root, job)["events"] == before["events"]
    assert values(root, job)["client_name"] == ("Baker & Finch", "set")


@pytest.mark.req("ENG-19")
def test_retried_start_returns_the_same_job(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    body = "!from user\nclient_name: Baker & Finch\n!end\n"
    a = eng("start", "small", body=body)
    b = eng("start", "small", body=body)
    assert b.job == a.job
    assert b.line("replayed")
    assert sorted(p.name for p in (root / "output").iterdir()) == [a.job]
    c = eng("start", "small", body="!from user\nclient_name: Other Co\n!end\n")
    assert c.job != a.job and not c.line("replayed")


EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "consulting_agreement"


@pytest.mark.req("ENG-19", "GEN-5")
def test_start_never_replays_another_packs_job_with_the_same_docx(tmp_path, d_kit):
    """Verifier's case: two packs whose .docx files are byte-identical."""
    root = tmp_path / "project"
    (root / "output").mkdir(parents=True)
    a = root / "templates" / "consulting_agreement"
    b = root / "templates" / "consulting_v2"
    shutil.copytree(EXAMPLE, a)
    shutil.copytree(EXAMPLE, b)
    (b / "consulting_agreement.docx").rename(b / "consulting_v2.docx")
    y = b / "coquill.yaml"
    y.write_text(y.read_text("utf-8").replace("review: required", "review: none"))
    eng = d_kit.Engine(root)
    first = eng("start", "consulting_agreement", body="!end\n")
    second = eng("start", "consulting_v2", body="!end\n")
    assert second.line("replayed") is None
    assert second.job != first.job and second.job.startswith("consulting_v2_")
    assert stored(root, second.job)["pack"] == "consulting_v2"
    again = eng("start", "consulting_v2", body="!end\n")  # its own retry still dedupes
    assert again.job == second.job and again.line("replayed")


@pytest.mark.req("ENG-19")
def test_set_in_file_survives_a_locked_job(tmp_path, d_kit):
    """Verifier's case: with the job locked, ``set --in`` exits 8 and the
    inbox file must still be there to send again."""
    import socket

    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    lock = root / "output" / job / f"{job}.job.json.lock"
    lock.write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "at": d_kit.NOW,
                "command": "set",
            }
        )
    )
    body = "!turn 2\nclient_name: Baker\n!end\n"
    r = eng("set", job, body=body, via="file", expect=8)
    assert r.line("error").startswith("E_LOCKED")
    kept = eng.model_files[-1]
    assert kept.read_text("utf-8") == body  # not consumed: nothing was applied
    lock.unlink()
    r = eng("set", job, "--in", str(kept))
    assert r.line("accepted") == "client_name"
    assert not kept.exists()  # consumed once applied and saved
    again_path = kept.parent / "again.txt"
    again_path.write_text(body)
    r = eng("set", job, "--in", str(again_path))
    assert r.line("replayed") and not again_path.exists()  # consumed on replay too


@pytest.mark.req("ENG-19")
def test_undone_turn_sent_again_is_applied_and_replays_show_the_current_view(
    tmp_path, d_kit
):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    eng("set", job, body="!turn 2\nclient_name: Baker\n!end\n")
    three = "!turn 3\nprovider_name: Acme\n!end\n"
    eng("set", job, body=three)
    eng("undo", job, "--turn", "3")
    assert "provider_name" not in values(root, job)
    r = eng("set", job, body=three)  # the same turn again, after the undo
    assert r.line("replayed") is None
    assert r.line("accepted") == "provider_name"
    assert values(root, job)["provider_name"] == ("Acme", "set")
    assert r.next_turn == 4

    # a replay of turn 2 now: its own line results, today's index and footer
    old = eng("set", job, body="!turn 2\nclient_name: Baker\n!end\n")
    assert old.line("replayed")
    assert old.line("accepted") == "client_name"
    assert old.next_turn == 4
    index = old.line("fields (* required, = filled, ? pending, ~ confirm, - skipped)")
    assert "provider_name=*" in index


@pytest.mark.req("ENG-19")
def test_start_body_must_be_turn_one(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    body = "!turn 2\nclient_name: X\n!end\n"
    for _ in range(2):  # retried: refused both times, nothing created
        r = eng("start", "small", body=body, expect=5)
        assert r.line("error").startswith("E_GRAMMAR: a start body is turn 1")
    assert list((root / "output").iterdir()) == []
    ok = "!turn 1\nclient_name: X\n!end\n"
    a = eng("start", "small", body=ok)
    b = eng("start", "small", body=ok)
    assert b.job == a.job and b.line("replayed")
    assert [p.name for p in (root / "output").iterdir()] == [a.job]


@pytest.mark.req("ENG-19")
def test_undo_last_turn_and_retried_undo_turn_n(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    eng("set", job, body=FULL.format(turn=2))
    v2 = values(root, job)
    r3 = eng(
        "set",
        job,
        body="!turn 3\nfee: 15000\n!pending provider_name: checking the name\n!end\n",
    )
    assert r3.state == "collecting"
    assert values(root, job)["provider_name"] == (None, "pending")

    undone = eng("undo", job, "--turn", "3")
    assert undone.state == "review"
    assert "fee SGD 15,000.00 -> SGD 12,000.00" in undone.lines("changed")
    assert values(root, job) == v2
    events = stored(root, job)["events"]

    again = eng("undo", job, "--turn", "3")  # the retry: a no-op replay
    assert again.line("replayed") and again.code == 0
    assert stored(root, job)["events"] == events

    older = eng("undo", job, "--turn", "1", expect=12)  # not the latest live turn
    assert "turn 1 is not the latest turn; undo turn 2 first" in older.line("error")

    # an undone turn is redone: another body under its number is applied
    redo = eng("set", job, body="!turn 3\nfee: 1\n!end\n")
    assert redo.line("replayed") is None
    assert redo.line("accepted") == "fee=SGD 1.00"
    assert values(root, job)["fee"][1] == "set"
    eng("undo", job, "--turn", "3")
    # undo without --turn takes the latest live turn (2)
    last = eng("undo", job)
    assert last.state == "collecting"
    assert values(root, job) == {}


@pytest.mark.req("ENG-19")
def test_skip_an_optional_field_only(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    r = eng("skip", job, "notes")
    assert r.line("accepted") == "notes=not given"
    assert "notes-" in r.line(
        "fields (* required, = filled, ? pending, ~ confirm, - skipped)"
    )
    assert values(root, job)["notes"] == (None, "skipped")

    req = eng("skip", job, "client_name", expect=12)
    assert req.line("error").startswith(
        "E_STATE: client_name cannot be skipped: required"
    )
    hidden = eng("skip", job, "seat_city", expect=12)
    assert hidden.line("error").startswith("E_STATE: seat_city cannot be skipped")
    typo = eng("skip", job, "notez", expect=6)
    assert typo.line("hint") == "did you mean notes?"
    assert set(values(root, job)) == {"notes"}


@pytest.mark.req("ENG-19")
def test_cancel_keeps_the_record_and_is_terminal(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng(
        "start", "small", body="!from user\nclient_name: Baker & Finch\n!end\n"
    ).job
    r = eng("cancel", job)
    assert r.state == "cancelled"
    folder = root / "output" / job
    assert r.lines("outputs") == [f"record output/{job}/record.md"]
    rec = json.loads((folder / "record.json").read_text("utf-8"))
    assert rec["events"][-1]["kind"] == "cancel"
    s = stored(root, job)
    assert s["status"] == "cancelled"
    assert s["scalars"]["client_name"]["value"] == "Baker & Finch"  # values kept
    events = s["events"]

    again = eng("cancel", job)
    assert again.state == "cancelled" and again.line("replayed")
    assert stored(root, job)["events"] == events
    assert eng("set", job, body="!turn 2\nfee: 1\n!end\n", expect=12).state == "error"
    assert eng("skip", job, "notes", expect=12).state == "error"
    assert eng("undo", job, expect=12).state == "error"
    assert eng("reopen", job, expect=12).line("hint").startswith("a cancelled job")
    assert eng("status", job).state == "cancelled"


def make_done(eng, job) -> list[str]:
    """Reach ``done`` through package L's ``finish``; the output paths."""
    r = eng("finish", job, "--no-pdf")
    assert r.state == "done", r.out
    return [ln.split(" ")[1] for ln in r.lines("outputs")]


@pytest.mark.req("ENG-19")
def test_reopen_a_done_job_as_a_new_version(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    assert eng("reopen", job, expect=12).line("error").startswith("E_STATE")
    eng("set", job, body=FULL.format(turn=2))
    outputs = make_done(eng, job)
    folder = root / "output" / job
    first = {p: (root / p).read_bytes() for p in outputs}
    assert eng("set", job, body="!turn 3\nfee: 1\n!end\n", expect=12).line("hint") == (
        f"reopen {job} first"
    )

    r = eng("reopen", job)
    assert r.state == "review"  # every value kept, so straight back to the table
    s = stored(root, job)
    assert s["version"] == 2 and s["status"] == "review"
    assert s["events"][-1]["kind"] == "reopen" or any(
        e["kind"] == "reopen" and e["data"]["version"] == 2 for e in s["events"]
    )
    changed = eng("set", job, body="!turn 3\nfee: 13000\n!end\n")
    assert changed.state == "review"
    assert "fee SGD 12,000.00 -> SGD 13,000.00" in changed.lines("changed")
    assert (
        "changed rows" in changed.out
    )  # a correction after review re-shows changed rows
    for p, data in first.items():  # earlier outputs untouched
        assert (root / p).read_bytes() == data


@pytest.mark.req("ENG-19")
def test_start_from_job_copies_values_to_confirm(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    a = eng("start", "small").job
    eng("set", a, body=FULL.format(turn=2))

    b = eng("start", "small", "--from-job", a, body="!from user\nfee: 9000\n!end\n")
    assert b.job != a
    # a retried --from-job start (before any later turn) is the same job
    again = eng("start", "small", "--from-job", a, body="!from user\nfee: 9000\n!end\n")
    assert again.job == b.job and again.line("replayed")
    assert b.state == "collecting"  # copied values need an explicit yes
    confirms = b.lines("confirm")
    assert any(c.startswith('client_name "Baker & Finch Energy LLP"') for c in confirms)
    assert all(c.endswith("Ask the user.") for c in confirms)
    v = values(root, b.job)
    assert v["client_name"] == ("Baker & Finch Energy LLP", "needs_confirm")
    assert v["fee"][1] == "set"  # the body's own line wins over the copy
    src = stored(root, b.job)
    assert src["from_job"] == a
    assert src["scalars"]["client_name"]["source"]["kind"] == "job"

    body = "!turn 2\n!confirm client_name\n!confirm provider_name\n!end\n"
    r = eng("set", b.job, body=body)
    assert values(root, b.job)["client_name"] == ("Baker & Finch Energy LLP", "set")
    assert r.state == "collecting"


@pytest.mark.req("ENG-19", "T2")
def test_resume_card_from_status(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    eng(
        "set",
        job,
        body="!turn 2\n!from suggested\nprovider_name: Acme Pte Ltd\n!from user\nclient_name: Baker & Finch\n!end\n",
    )
    card = eng("status", job)
    assert card.state == "collecting"
    assert card.tokens <= 400
    assert card.line("template") == 'small "Small Services Agreement" v1 (ready)'
    assert card.line("unconfirmed") == "provider_name"
    assert len(card.lines("recent")) == 3
    assert card.lines("reminder") == [
        "one `set` per user message with `!turn`; relay the table as given",
        "never draft the document yourself; on an error, stop",
    ]
    assert card.line("progress").startswith("1/")
    assert card.next_turn == 3
    assert card.line("fields (* required, = filled, ? pending, ~ confirm, - skipped)")
    j = eng("status", job, json=True)
    assert j.data["payload"]["unconfirmed"] == ["provider_name"]


@pytest.mark.req("ENG-19", "T2")
def test_from_job_on_eighty_fields_stays_in_budget(tmp_path, d_kit):
    """Eighty copied values to confirm: none can collapse in the index, and
    the resume card caps its ``unconfirmed:`` list (the kit asserts the
    1,100- and 400-token budgets on each response)."""
    root = d_kit.project(tmp_path, ("big80",))
    eng = d_kit.Engine(root)
    a = eng("start", "big80").job
    names = d_kit.big_names()
    lines = [f"{n}: {d_kit.big_value(n, i)}" for i, n in enumerate(names, 1)]
    eng("set", a, body="!turn 2\n" + "\n".join(lines) + "\n!end\n")
    b = eng("start", "big80", "--from-job", a)
    assert b.line("progress") == "0/80 required, 80 to confirm"
    card = eng("status", b.job)
    assert card.tokens <= 400
    assert card.line("unconfirmed").endswith(f"+74 more (status {b.job} --table 1)")


@pytest.mark.req("T2")
def test_confirming_eighty_copied_values_stays_in_budget(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("big80",))
    eng = d_kit.Engine(root)
    a = eng("start", "big80").job
    names = d_kit.big_names()
    lines = [f"{n}: {d_kit.big_value(n, i)}" for i, n in enumerate(names, 1)]
    eng("set", a, body="!turn 2\n" + "\n".join(lines) + "\n!end\n")
    b = eng("start", "big80", "--from-job", a).job
    body = "!turn 2\n" + "\n".join(f"!confirm {n}" for n in names) + "\n!end\n"
    r = eng("set", b, body=body)  # the kit asserts <= 1,100 tokens
    assert r.state == "review"


NON_LATIN = "Baker & Finch Énergie 株式会社 தமிழ் LLP"


@pytest.mark.req("ENG-19")
def test_heredoc_and_file_transports_carry_text_intact(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    started = eng("start", "small", body="", via="heredoc")
    job, term = started.job, started.terminator
    tricky = 'O\'Brien & "Sons" $HOME `id` C:\\path\\to'
    body = (
        "!turn 2\n" f"client_name: {NON_LATIN}\n" f"provider_name: {tricky}\n" "!end\n"
    )
    r = eng("set", job, body=body, via="heredoc", terminator=term)
    assert r.code == 0
    v = values(root, job)
    assert v["client_name"][0] == NON_LATIN
    assert v["provider_name"][0] == tricky  # no expansion, no quote loss

    long_value = ("A clause of eleven thousand characters. " * 300)[:11000]
    block = "\n".join("  " + long_value[i : i + 100] for i in range(0, 11000, 100))
    fbody = f"!turn 3\nnotes: |\n{block}\n!end\n"
    f = eng("set", job, body=fbody, via="file")
    assert f.code == 0
    got = stored(root, job)["scalars"]["notes"]["entered"]
    assert got.replace("\n", "") == long_value
    assert not eng.model_files[-1].exists()  # the inbox file was consumed
    assert "accepted: notes" in f.out and len(f.out) < 2000  # echo kept short

    # a bare terminator line inside the here-document cuts the body short:
    # refused whole, nothing applied
    events = stored(root, job)["events"]
    cut = f"!turn 4\nfee: 500\n{term}\nprovider_name: lost\n!end\n"
    refused = eng("set", job, body=cut, via="heredoc", terminator=term, expect=None)
    assert refused.code == 5
    assert refused.line("error").startswith("E_TRUNCATED")
    assert stored(root, job)["events"] == events
