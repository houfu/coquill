"""ENG-13 in use: every interview command of package D in ``--json`` mode
prints the ``coquill.response/1`` envelope, and every value validates against
the checked-in snapshot ``tests/unit/protocol/snapshots/response_schema.json``
(the kit validates each response recursively, payload included)."""

from __future__ import annotations

import shutil

import pytest

FULL = """\
!turn {turn}
client_name: Baker & Finch Energy LLP
provider_name: Acme Pte Ltd
!quote governing_law: Singapore law
governing_law: singapore
seat_city: Singapore
!quote include_confidentiality: no
include_confidentiality: no
milestones[+].title: Site survey
milestones[-1].due_date: 5/12
fee: 12000
!end
"""


@pytest.mark.req("ENG-13")
def test_every_d_command_validates_in_json_mode(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small", "big80"))
    eng = d_kit.Engine(root, json=True)

    assert (
        eng("find", body="services agreement\n!end\n").data["payload"]["match"]
        == "exact"
    )
    assert (
        eng("find", body="nothing like it\n!end\n").data["payload"]["match"] == "none"
    )
    assert eng("notice").data["notice"]
    assert eng("notice", "--role", "lawyer").data["outputs"][0]["kind"] == "notice"

    s = eng(
        "start",
        "small",
        body="!from user\nclient_name: Baker\nfee: twelve\n!end\n",
        expect=4,
    )
    job = s.job
    assert s.data["lines"][1]["status"] == "rejected"
    assert s.data["footer"] == {"next_turn": 2, "terminator": s.terminator}
    r = eng("set", job, body=FULL.format(turn=2), expect=0)
    assert r.data["state"] in ("collecting", "review")
    assert any(ln["status"] == "confirm" for ln in r.data["lines"])  # 5/12 to confirm
    eng("set", job, body=FULL.format(turn=2), expect=0)  # replayed
    eng(
        "set", job, body="!turn 2\nfee: 1\n!end\n", expect=5
    )  # conflict: error envelope
    eng("set", job, body="!turn 3\n!confirm milestones[1].due_date\n!end\n")
    assert (
        eng("explain", job, "governing_law").data["payload"]["field"] == "governing_law"
    )
    eng("explain", job, "nope", expect=6)
    assert eng("status").data["payload"]["jobs"]
    assert eng("status", job).data["payload"]["reminder"]
    assert eng("status", job, "--table", "1").data["review"]["page"] == 1
    eng("skip", job, "client_name", expect=12)  # required: refused
    eng("undo", job)
    eng("undo", job, "--turn", "3")  # repeat: replayed
    eng("skip", job, "notes")
    eng("set", job, body="!turn 4\n!confirm milestones[1].due_date\n!end\n")
    eng("cancel", job)
    eng("cancel", job)
    eng("reopen", job, expect=12)
    eng("set", "author/small", body="!turn 1\n!end\n", expect=7)
    eng("status", "nope_2026-01-01_01", expect=6)

    big = eng("start", "big80")
    names = d_kit.big_names()
    lines = [f"{n}: {d_kit.big_value(n, i)}" for i, n in enumerate(names, 1)]
    r = eng("set", big.job, body="!turn 2\n" + "\n".join(lines) + "\n!end\n")
    assert r.data["state"] == "review"
    assert r.data["review"]["pages"] >= 2
    p2 = eng("status", big.job, "--table", "2")
    assert p2.data["review"]["page"] == 2 and p2.data["payload"] is None
    assert eng("finish", big.job, "--no-pdf").data["state"] == "done"
    reopened = eng("reopen", big.job)
    assert reopened.data["state"] == "review" and reopened.data["review"]["pages"] >= 2

    # resume of an attached file
    other = tmp_path / "other"
    (other / "in").mkdir(parents=True)
    shutil.copy(root / "output" / big.job / f"{big.job}.job.json", other / "in")
    eng2 = d_kit.Engine(other, json=True)
    res = eng2(
        "resume",
        str(other / "in" / f"{big.job}.job.json"),
        "--template",
        str(root / "templates" / "big80"),
    )
    assert res.data["payload"]["template"].startswith("big80")
    assert len(eng.calls) + len(eng2.calls) >= 25
