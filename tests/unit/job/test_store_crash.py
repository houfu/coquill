"""ENG-5: killing the session mid-interview loses nothing recorded.

A child process opens the job, records answers and saves, and is killed with
SIGKILL at fixed points inside the write (temp file half written, temp file
complete but not yet renamed, renamed but directory not yet synced) and at
random moments in a loop of saves. After every kill the job file on disk must
be a complete, loadable state equal to the last finished save or the one being
written, never a torn mixture; the lock it left behind must not lose the job.
"""

from __future__ import annotations

import json
import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from coquill_engine import paths
from coquill_engine.errors import InputRefused
from coquill_engine.job import events, store
from coquill_engine.schema.job import SourceKind, ValueEntry, ValueSource

pytestmark = pytest.mark.skipif(
    not hasattr(signal, "SIGKILL"), reason="needs POSIX SIGKILL"
)

ENGINE = Path(__file__).resolve().parents[3] / "engine"
NOW = "2026-12-01T09:30:00Z"

CHILD = r"""
import os, signal, sys
from coquill_engine import paths, util
from coquill_engine.job import events, store
from coquill_engine.schema.job import SourceKind, ValueEntry, ValueSource

root, job_id, mode, rounds = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])

def die():
    os.kill(os.getpid(), signal.SIGKILL)

if mode == "mid_write":
    real_write = os.write
    def half_write(fd, data):
        if len(data) < 10000:  # the lock file: let it through
            return real_write(fd, data)
        real_write(fd, bytes(data[: len(data) // 2]))
        die()
    os.write = half_write
elif mode == "before_replace":
    os.replace = lambda *a, **k: die()
elif mode == "after_replace":
    util._fsync_dir = lambda directory: die()
elif mode == "before_link":
    os.link = lambda *a, **k: die()  # the lock's temp file is written, not yet linked

proj = paths.discover(root)
for r in range(rounds):
    with store.open_job(proj, job_id, command="set") as job:
        n = len(job.events)
        for i in range(3):
            name = "field_%d_%d" % (n, i)
            # Large values make each write slow enough to be killed inside it.
            text = ("answer %d " % n) * 4000
            entry = ValueEntry(value=text, entered=text, source=ValueSource(SourceKind.USER))
            ev = events.append(job, "value_set", at="2026-12-01T09:30:00Z", path=name, entry=entry)
            entry.seq = ev.seq
            job.scalars[name] = entry
        store.save(proj, job)
    print("saved", len(job.events), flush=True)
"""


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("COQUILL_PROJECT", raising=False)
    monkeypatch.setenv("COQUILL_NOW", NOW)


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "templates").mkdir()
    return paths.discover(str(tmp_path))


def start_job(proj) -> str:
    job = store.create(proj, pack="consulting_agreement", today="2026-12-01")
    for name in ("client_name", "consultant_name"):
        entry = ValueEntry(
            value=name.upper(), entered=name, source=ValueSource(SourceKind.USER)
        )
        entry.seq = events.append(job, "value_set", at=NOW, path=name, entry=entry).seq
        job.scalars[name] = entry
    store.save(proj, job)
    return job.job_id


def child(proj, job_id, mode, rounds=1) -> subprocess.Popen:
    env = dict(os.environ, PYTHONPATH=str(ENGINE), COQUILL_NOW=NOW)
    return subprocess.Popen(
        [sys.executable, "-B", "-c", CHILD, str(proj.root), job_id, mode, str(rounds)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def assert_consistent(proj, job_id):
    """The checker: complete JSON, consecutive log, every value's event present."""
    job = store.load(proj, job_id)
    assert [e.seq for e in job.events] == list(range(1, len(job.events) + 1))
    logged = {e.data.get("path") for e in job.events if e.kind == "value_set"}
    assert set(job.scalars) == logged
    for name, entry in job.scalars.items():
        assert job.events[entry.seq - 1].data["entry"]["value"] == entry.value
    return job


@pytest.mark.req("ENG-5")
def test_checker_rejects_a_torn_job_file(proj):
    """Control: a job file cut short is detected, so the checks below can fail."""
    job_id = start_job(proj)
    path = paths.job_file(proj, job_id)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    with pytest.raises(InputRefused):
        store.load(proj, job_id)


@pytest.mark.req("ENG-5", "ENG-19")
@pytest.mark.parametrize(
    "mode,survives",
    [("mid_write", "before"), ("before_replace", "before"), ("after_replace", "after")],
)
def test_kill_inside_a_write(proj, mode, survives):
    job_id = start_job(proj)
    path = paths.job_file(proj, job_id)
    before = path.read_bytes()
    proc = child(proj, job_id, mode)
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == -signal.SIGKILL, err

    job = assert_consistent(proj, job_id)
    if survives == "before":
        assert path.read_bytes() == before  # the earlier state, byte for byte
        assert len(job.events) == 3
        leftovers = [p.name for p in path.parent.iterdir() if ".tmp-" in p.name]
        # ignored by readers; removed by the next command that takes the lock
        assert len(leftovers) == 1
    else:
        assert len(job.events) == 6  # the save that was under way is complete
    assert store.list_jobs(proj)[0].job_id == job_id

    # The killed command's lock is still there; the next command breaks it at
    # once (same host, dead pid) and records that it did.
    assert Path(f"{path}.lock").exists()
    with store.open_job(proj, job_id, command="set") as held:
        assert held.events[-1].kind == "resumed"
        store.save(proj, held)
    assert_consistent(proj, job_id)
    assert not Path(f"{path}.lock").exists()
    # ... and it removed the copy of the answers the kill left (DESIGN.md §9.8)
    assert [p.name for p in path.parent.iterdir()] == [path.name]


@pytest.mark.req("ENG-5", "ENG-19")
def test_kill_while_taking_the_lock_leaves_nothing_for_long(proj):
    """Killed between writing the lock's temp file and linking it: no lock is
    held, the temp file stays, and the next command removes it."""
    job_id = start_job(proj)
    path = paths.job_file(proj, job_id)
    before = path.read_bytes()
    proc = child(proj, job_id, "before_link")
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == -signal.SIGKILL, err
    left = sorted(p.name for p in path.parent.iterdir() if p != path)
    assert len(left) == 1 and left[0].startswith(f"{path.name}.lock.tmp-"), left
    assert path.read_bytes() == before
    with store.open_job(proj, job_id, command="set") as held:
        assert held.events[-1].kind != "resumed"  # no lock was ever published
    assert [p.name for p in path.parent.iterdir()] == [path.name]


@pytest.mark.req("ENG-5")
def test_kill_at_random_moments_never_tears_or_loses_a_save(proj):
    job_id = start_job(proj)
    rng = random.Random(20261201)
    seen = 3
    kills = 0
    for _ in range(12):
        proc = child(proj, job_id, "loop", rounds=10_000)
        # Wait for at least one completed save, then kill at a random moment.
        first = proc.stdout.readline()
        assert first.startswith("saved"), proc.stderr.read()
        completed = int(first.split()[1])
        time.sleep(rng.uniform(0, 0.05))
        proc.send_signal(signal.SIGKILL)
        rest, _ = proc.communicate(timeout=60)
        for line in rest.splitlines():
            if line.startswith("saved"):
                completed = int(line.split()[1])
        kills += proc.returncode == -signal.SIGKILL
        job = assert_consistent(proj, job_id)
        # Nothing a finished save recorded is lost; at most the save under way
        # (3 value events, plus a resumed event) is ahead of what was printed.
        assert len(job.events) >= completed >= seen
        assert len(job.events) <= completed + 4
        seen = len(job.events)
    assert kills == 12
