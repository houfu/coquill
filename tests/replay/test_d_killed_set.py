"""A `set` killed after the job file's temp copy is written and before it is
renamed leaves that copy, answers included, in the job folder. The next
command on the job removes it (DESIGN.md §9.8).

The random kills of `tests/verification` reach this window only by chance
(once, on CI, on 2026-12-06). Here the kill is put in it on purpose: the
engine runs as it does for the skill, one process per call, with `os.replace`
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

KILLED_AT_THE_RENAME = r"""
import os, runpy, signal, sys

real = os.replace
def replace(src, dst, *a, **k):
    if str(dst).endswith(".job.json"):
        os.kill(os.getpid(), signal.SIGKILL)
    return real(src, dst, *a, **k)
os.replace = replace
sys.argv = ["coquill_engine"] + sys.argv[1:]
runpy.run_module("coquill_engine", run_name="__main__")
"""


def _killed(eng, *args, body):
    proc = subprocess.run(
        [sys.executable, "-B", "-c", KILLED_AT_THE_RENAME, *args]
        + ["--project", str(eng.root)],
        input=body.encode("utf-8"),
        capture_output=True,
        env=eng.env(),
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
