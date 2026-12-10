"""What a killed command leaves in a job folder, and what clears it
(DESIGN.md §9.8).

A `set` killed after the job file's temp copy is written and before it is
renamed leaves that copy, answers included. The next command on the job
removes it. A `start` or `fill` killed before its first save leaves a folder
with no job file, holding only a lock and that temp copy: `purge` takes it.
`fill` saves the job file before it renders, so killed any later it leaves a
job that `status` lists, `finish` completes and `purge` removes.

The random kills of `tests/verification` reach these windows only by chance
(once, on CI, on 2026-12-06). Here each kill is placed on purpose: the engine
runs as it does for the skill, one process per call, with one function
swapped for SIGKILL."""

from __future__ import annotations

import json
import signal
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not hasattr(signal, "SIGKILL"), reason="needs POSIX SIGKILL"
)

KILLED_AT_A_RENAME = r"""
import os, runpy, signal, sys

real, seen = os.replace, [0]
def replace(src, dst, *a, **k):
    if str(dst).endswith(".job.json"):
        seen[0] += 1
        if seen[0] == NTH:
            os.kill(os.getpid(), signal.SIGKILL)
    return real(src, dst, *a, **k)
os.replace = replace
sys.argv = ["coquill_engine"] + sys.argv[1:]
runpy.run_module("coquill_engine", run_name="__main__")
"""
#: killed at the rename of the command's first save of the job file
KILLED_AT_THE_RENAME = KILLED_AT_A_RENAME.replace("NTH", "1")
#: `fill` saves twice: before the render and after it
KILLED_AT_THE_SECOND_RENAME = KILLED_AT_A_RENAME.replace("NTH", "2")


KILLED_IN_THE_RENDER = r"""
import os, runpy, signal, sys
import coquill_engine.render.renderer as renderer

def die(*a, **k):
    os.kill(os.getpid(), signal.SIGKILL)
renderer._fix_zip_times = die  # the document is rendered, nothing moved yet
sys.argv = ["coquill_engine"] + sys.argv[1:]
runpy.run_module("coquill_engine", run_name="__main__")
"""

ANSWERS = {
    "client_name": "Merlion Robotics Pte. Ltd.",
    "provider_name": "Tan Advisory LLP",
    "governing_law": "singapore",
    "seat_city": "Singapore",
    "include_confidentiality": False,
    "fee": 5000,
    "milestones": [{"title": "Survey", "due_date": "2027-03-01"}],
}


def _killed(eng, *args, body="", script=KILLED_AT_THE_RENAME):
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script, *args] + ["--project", str(eng.root)],
        input=body.encode("utf-8"),
        capture_output=True,
        env=eng.env(),
        cwd=eng.root,
    )
    assert proc.returncode == -signal.SIGKILL, proc.stderr.decode("utf-8", "replace")


def _temp_files(folder):
    return sorted(p.name for p in folder.iterdir() if ".tmp-" in p.name)


@pytest.mark.req("ENG-5", "GEN-4")
def test_the_retry_removes_the_copy_a_killed_set_left(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small", body="!from user\nclient_name: X\n!end\n").job
    folder = root / "output" / job
    state = folder / f"{job}.job.json"
    before = state.read_bytes()
    body = "!turn 2\n!from user\nclient_name: Merlion Robotics Pte. Ltd.\n!end\n"

    _killed(eng, "set", job, body=body)
    left = _temp_files(folder)
    assert len(left) == 1 and left[0].startswith(f"{job}.job.json.tmp-"), left
    assert b"Merlion Robotics" in (folder / left[0]).read_bytes()
    assert state.read_bytes() == before  # the turn was not recorded

    # reading changes nothing: only a command that takes the lock clears up
    assert eng("status", job).state == "collecting"
    assert _temp_files(folder) == left

    retry = eng("set", job, body=body)  # the retry the skill would send
    assert retry.state != "error"
    assert _temp_files(folder) == []
    assert not (folder / f"{job}.job.json.lock").exists()
    saved = json.loads(state.read_text("utf-8"))
    assert "2" in saved["turns"]
    # the kill is on the record (the broken lock), the removal is not
    kinds = [e["kind"] for e in saved["events"]]
    assert "resumed" in kinds
    assert not any(".tmp-" in json.dumps(e) for e in saved["events"])


def _tree(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


@pytest.mark.req("ENG-21", "ENG-5")
def test_purge_clears_the_folder_a_killed_start_left(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    body = "!from user\nclient_name: Merlion Robotics Pte. Ltd.\n!end\n"
    _killed(eng, "start", "small", body=body)
    (folder,) = (root / "output").iterdir()
    job = folder.name
    left = _tree(folder)
    assert len(left) == 2 and f"{job}.job.json.lock" in left, left
    (temp,) = (p for p in folder.iterdir() if ".tmp-" in p.name)
    assert b"Merlion Robotics" in temp.read_bytes()  # the answers, and no job file

    assert eng("status").line("open") == "none"
    assert eng("status", job, expect=None).code != 0
    assert _tree(folder) == left

    listed = eng("purge", job)
    assert temp.name in listed.out and "would_remove" in listed.out
    assert temp.exists()
    done = eng("purge", job, "--yes")
    assert "removed" in done.out and not folder.exists()
    assert eng("start", "small", body=body).job == job  # the id is free again


def _fill_killed(eng, tmp_path, script):
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(ANSWERS), encoding="utf-8")
    _killed(eng, "fill", "small", "--answers", str(answers), "--no-pdf", script=script)
    (folder,) = (eng.root / "output").iterdir()
    return folder


@pytest.mark.req("ENG-21", "ENG-5")
def test_purge_clears_a_fill_killed_at_its_first_save(tmp_path, d_kit):
    """Nothing is rendered before the first save, so the folder holds a lock
    and the temp copy and nothing else."""
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    folder = _fill_killed(eng, tmp_path, KILLED_AT_THE_RENAME)
    job = folder.name
    left = _tree(folder)
    assert len(left) == 2 and f"{job}.job.json.lock" in left, left
    assert _temp_files(folder) and f"{job}.job.json" not in left
    assert eng("status").line("open") == "none"
    eng("purge", job, "--yes")
    assert not folder.exists()


@pytest.mark.req("ENG-21", "ENG-5")
@pytest.mark.parametrize(
    "script,has_documents",
    [(KILLED_IN_THE_RENDER, False), (KILLED_AT_THE_SECOND_RENAME, True)],
    ids=["in_the_render", "after_its_documents_were_made"],
)
@pytest.mark.parametrize("then", ["finish", "purge"])
def test_a_fill_killed_after_its_first_save_leaves_a_job(
    tmp_path, d_kit, script, has_documents, then
):
    """Killed in the render or after the documents are in place: the job file
    is there, so the folder is a job like any other. Before `fill` saved
    first, the second case left documents that no command could remove."""
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    folder = _fill_killed(eng, tmp_path, script)
    job = folder.name
    left = _tree(folder)
    state = folder / f"{job}.job.json"
    assert state.name in left, left
    saved = json.loads(state.read_text("utf-8"))
    assert saved["unattended"] is True and saved["status"] != "done"
    assert saved["scalars"]["client_name"]["value"] == ANSWERS["client_name"]
    assert bool([n for n in left if n.endswith(".docx") and "/" not in n]) == (
        has_documents
    )
    assert bool([n for n in left if n.endswith(".partial")]) == (not has_documents)
    assert (eng("status").line("open") or "").startswith(job)

    if then == "purge":
        eng("purge", job, "--yes")
        assert not folder.exists()
        return
    done = eng("finish", job, "--no-pdf")
    assert done.state == "done"
    after = _tree(folder)
    assert [n for n in after if n.endswith(".docx")]
    assert not [n for n in after if ".tmp-" in n or ".partial" in n or ".lock" in n]
    saved = json.loads(state.read_text("utf-8"))
    assert saved["unattended"] is True and saved["status"] == "done"
