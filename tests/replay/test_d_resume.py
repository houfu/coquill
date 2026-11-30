"""Resuming (GEN-7), the no-folder case (GEN-14) and ``status`` housekeeping
(ENG-21: stale jobs, damaged job files)."""

from __future__ import annotations

import json
import shutil

import pytest


def values(job_path):
    s = json.loads(job_path.read_text("utf-8"))
    out = {
        k: (v["value"], v["state"], v["source"]["kind"])
        for k, v in s["scalars"].items()
    }
    for name, rows in s["lists"].items():
        for i, item in enumerate(rows, 1):
            for attr, v in item["fields"].items():
                out[f"{name}[{i}].{attr}"] = (
                    v["value"],
                    v["state"],
                    v["source"]["kind"],
                )
    return out


TURN2 = """\
!turn 2
client_name: Baker & Finch Energy LLP
!quote governing_law: Singapore, please
governing_law: singapore
seat_city: Singapore
milestones[+].title: Site survey
milestones[-1].due_date: 5 Jan 2027
!from suggested
provider_name: Acme Pte Ltd
!end
"""

TURN3 = """\
!turn 3
!confirm provider_name
!quote include_confidentiality: yes, three years of confidentiality
include_confidentiality: yes
confidentiality_years: 3
fee: 8500.50
notes: |
  Work starts after the survey.
  Invoices monthly.
!end
"""


@pytest.mark.req("GEN-7")
def test_resume_from_the_folder_in_a_later_session(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    eng("set", job, body=TURN2)
    job_path = root / "output" / job / f"{job}.job.json"
    before = values(job_path)

    # a later session: the model has lost the job id and re-orients
    later = d_kit.Engine(root, now="2026-12-03T02:00:00Z")
    listing = later("status")
    assert listing.state == "info"
    assert listing.lines("open") == [
        f"{job} small collecting 4/7 last 2026-12-01T01:30:00Z"
    ]
    card = later("status", job)
    assert card.tokens <= 400
    assert card.line("unconfirmed") == "provider_name"
    assert card.next_turn == 3
    r = later("set", job, body=TURN3)
    assert r.state == "review"
    after = values(job_path)
    for key, val in before.items():  # no value lost
        if key == "provider_name":
            assert after[key][0] == val[0] and after[key][1] == "set"
        else:
            assert after[key] == val
    # a one-line text field: the line break of the block becomes a space
    assert after["notes"][0] == "Work starts after the survey. Invoices monthly."


@pytest.mark.req("GEN-14", "GEN-7")
def test_no_folder_interview_resumes_from_the_attached_job_file(tmp_path, d_kit):
    # session 1: an empty folder (no templates/, no output/), template uploaded
    root1 = tmp_path / "session1"
    root1.mkdir()
    upload1 = d_kit.small_pack(root1 / "uploads")
    eng1 = d_kit.Engine(root1)
    started = eng1("start", str(upload1))
    job = started.job
    assert (root1 / ".coquill" / "scratch").is_file()  # scratch, remembered
    assert not started.line("deliver")  # collecting: nothing to hand over yet
    eng1("set", job, body=TURN2)
    card = eng1("status", job)
    delivered = card.line("deliver")
    assert delivered == str(root1 / "output" / job / f"{job}.job.json")
    before = values(root1 / "output" / job / f"{job}.job.json")

    # session 2: a fresh empty folder holding only what the user attaches
    root2 = tmp_path / "session2"
    (root2 / "attached").mkdir(parents=True)
    shutil.copy(delivered, root2 / "attached" / f"{job}.job.json")
    shutil.copytree(upload1, root2 / "uploads" / "small")
    shutil.rmtree(root1)  # nothing of session 1 remains
    eng2 = d_kit.Engine(root2, now="2026-12-02T03:00:00Z")
    resumed = eng2(
        "resume",
        str(root2 / "attached" / f"{job}.job.json"),
        "--template",
        str(root2 / "uploads" / "small"),
    )
    assert resumed.state == "collecting" and resumed.job == job
    assert resumed.tokens <= 400
    assert resumed.line("deliver") == str(root2 / "output" / job / f"{job}.job.json")
    assert values(root2 / "output" / job / f"{job}.job.json") == before

    # the next set needs no --template: the job is bound to the upload
    r = eng2("set", job, body=TURN3)
    assert r.state == "review"
    final = root2 / "output" / job / f"{job}.job.json"
    assert r.line("deliver") == str(final)
    after = values(final)
    for key, val in before.items():
        assert after[key][0] == val[0]  # no value lost
    stored = json.loads(final.read_text("utf-8"))
    assert any(e["kind"] == "resumed" for e in stored["events"])

    # re-attaching the older file is refused: the folder's copy is newer
    older = eng2("resume", str(root2 / "attached" / f"{job}.job.json"), expect=5)
    assert "newer" in older.line("error")


@pytest.mark.req("ENG-21")
def test_status_lists_stale_jobs_and_reports_damaged_files(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    old = eng("start", "small").job
    eng("cancel", old)
    fresh = eng(
        "start",
        "small",
        body="!from user\nclient_name: Baker\n!end\n",
        now="2026-12-10T01:00:00Z",
    ).job
    broken = root / "output" / "small_2026-11-01_01"
    broken.mkdir()
    (broken / "small_2026-11-01_01.job.json").write_text("{not json", encoding="utf-8")

    day13 = eng("status", now="2026-12-14T01:00:00Z", json=True)
    jobs = {j["job"]: j for j in day13.data["payload"]["jobs"]}
    assert old not in jobs  # cancelled and not stale: nothing to show
    assert jobs[fresh]["stale"] is False

    day15 = eng("status", now="2026-12-16T01:31:00Z")
    lines = day15.lines("open")  # newest first
    assert lines[0].startswith(f"{fresh} small collecting")
    assert not lines[0].endswith("stale")
    assert f"{old} small cancelled" in lines[1] and lines[1].endswith(" stale")
    path = broken / "small_2026-11-01_01.job.json"
    damaged = day15.lines("damaged")
    assert len(damaged) == 1
    assert damaged[0].startswith(f"{path}: ")
    assert "not a CoQuill job file" in damaged[0]
    assert day15.lines("checks") == []

    later = eng("status", now="2026-12-25T01:01:00Z", json=True)
    assert all(j["stale"] for j in later.data["payload"]["jobs"])
    assert later.data["payload"]["damaged"][0]["path"] == str(path)
    assert later.data["checks"] == []


@pytest.mark.req("ENG-21", "T2")
def test_status_with_sixty_open_jobs_stays_in_budget(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    for i in range(60):
        eng(
            "start",
            "small",
            body=f"!from user\nclient_name: Client {i:02d}\n!end\n",
            now=f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00Z",
        )
    r = eng("status", now="2026-12-02T01:00:00Z")  # the kit asserts <= 1,100
    lines = r.lines("open")
    assert r.tokens <= 1100
    assert lines[-1] == "+45 more (status <job> for each)"
    shown = lines[:-1]
    assert len(shown) == 15
    assert shown[0].startswith("small_2026-12-01_60 ")  # newest first
    j = eng("status", now="2026-12-02T01:00:00Z", json=True)
    assert len(j.data["payload"]["jobs"]) == 60  # JSON is not budgeted
