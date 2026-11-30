"""util: atomic writes, the clock and the job lock (ENG-19, ENG-5, T3)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time

import pytest

from coquill_engine import util
from coquill_engine.errors import LockedError

NOW = "2026-12-01T09:30:00Z"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("COQUILL_PROJECT", raising=False)
    monkeypatch.setenv("COQUILL_NOW", NOW)


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()  # reaped: a zombie would still count as alive
    return proc.pid


def write_lock(path, *, pid, host, at, command="set"):
    lock = path.with_name(path.name + ".lock")
    lock.write_text(
        json.dumps({"pid": pid, "host": host, "at": at, "command": command})
    )
    return lock


# --- clock --------------------------------------------------------------------


@pytest.mark.req("ENG-5")
def test_utc_now_iso_honours_coquill_now(monkeypatch):
    assert util.utc_now_iso() == NOW
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T17:30:00.123456+08:00")
    assert util.utc_now_iso() == "2026-12-01T09:30:00Z"
    monkeypatch.delenv("COQUILL_NOW")
    assert util.utc_now_iso().endswith("Z") and len(util.utc_now_iso()) == 20


# --- atomic_write -------------------------------------------------------------


@pytest.mark.req("ENG-19", "ENG-5")
def test_atomic_write_replaces_whole_file_and_leaves_no_temp(tmp_path):
    target = tmp_path / "sub" / "job.json"
    util.atomic_write(target, b"first")
    util.atomic_write(target, "second é".encode())
    assert target.read_bytes() == "second é".encode()
    assert sorted(p.name for p in target.parent.iterdir()) == ["job.json"]


@pytest.mark.req("ENG-19", "ENG-5")
def test_atomic_write_failure_keeps_old_file(tmp_path, monkeypatch):
    target = tmp_path / "job.json"
    util.atomic_write(target, b"old")

    def boom(*args):
        raise OSError("disk full")

    monkeypatch.setattr(util.os, "replace", boom)
    with pytest.raises(OSError):
        util.atomic_write(target, b"new" * 1000)
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["job.json"]


@pytest.mark.req("ENG-19")
def test_hashes(tmp_path):
    f = tmp_path / "x"
    f.write_bytes(b"abc")
    assert util.sha256_file(f) == util.sha256_bytes(b"abc")


# --- FileLock -----------------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_lock_is_exclusive_and_released(tmp_path):
    job = tmp_path / "a.job.json"
    with util.FileLock(job, command="set") as lock:
        held = json.loads((tmp_path / "a.job.json.lock").read_text())
        assert held["pid"] == os.getpid() and held["command"] == "set"
        assert held["at"] == NOW and held["host"] == socket.gethostname()
        with pytest.raises(LockedError) as err:
            with util.FileLock(job, command="status"):
                pass
        assert err.value.exit_code == 8 and "open elsewhere" in err.value.message
        assert lock.broken is None
    assert not (tmp_path / "a.job.json.lock").exists()


@pytest.mark.req("ENG-19", "ENG-5")
def test_lock_of_dead_pid_on_this_host_is_broken_at_once(tmp_path):
    job = tmp_path / "a.job.json"
    write_lock(job, pid=dead_pid(), host=socket.gethostname(), at=NOW)
    with util.FileLock(job, command="set") as lock:
        assert lock.broken["command"] == "set"
    assert not (tmp_path / "a.job.json.lock").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == []


@pytest.mark.req("ENG-19")
def test_lock_of_live_pid_on_this_host(tmp_path):
    job = tmp_path / "a.job.json"
    write_lock(job, pid=os.getppid(), host=socket.gethostname(), at=NOW)
    with pytest.raises(LockedError):
        with util.FileLock(job, command="set"):
            pass
    # Older than 10 minutes: broken whatever the pid (no call lasts that long).
    write_lock(
        job, pid=os.getppid(), host=socket.gethostname(), at="2026-12-01T09:19:00Z"
    )
    with util.FileLock(job, command="set") as lock:
        assert lock.broken["at"] == "2026-12-01T09:19:00Z"


@pytest.mark.req("ENG-19")
def test_lock_from_another_host(tmp_path):
    job = tmp_path / "a.job.json"
    write_lock(job, pid=1, host="cloud-session-old", at="2026-12-01T09:25:00Z")
    with pytest.raises(LockedError):  # young: may be live elsewhere
        with util.FileLock(job, command="set"):
            pass
    write_lock(job, pid=1, host="cloud-session-old", at="2026-12-01T09:15:00Z")
    with util.FileLock(job, command="set") as lock:
        assert lock.broken["host"] == "cloud-session-old"


@pytest.mark.req("ENG-19", "ENG-5")
def test_unreadable_lock_is_aged_by_file_time(tmp_path):
    job = tmp_path / "a.job.json"
    lock = tmp_path / "a.job.json.lock"
    lock.write_bytes(b"")  # killed between create and write
    with pytest.raises(LockedError):
        with util.FileLock(job, command="set"):
            pass
    old = time.time() - 3600
    os.utime(lock, (old, old))
    with util.FileLock(job, command="set") as held:
        assert held.broken == {"unreadable": True}


@pytest.mark.req("ENG-19")
def test_exit_leaves_a_lock_that_is_not_ours(tmp_path):
    job = tmp_path / "a.job.json"
    lock_path = tmp_path / "a.job.json.lock"
    with util.FileLock(job, command="set"):
        lock_path.unlink()
        lock_path.write_text('{"pid": 1, "host": "x", "at": "z", "command": "o"}')
    assert lock_path.exists()
    lock_path.unlink()
    with util.FileLock(job, command="purge"):
        lock_path.unlink()  # purge deleted the whole folder
    assert not lock_path.exists()


KILL_IN_LOCK = r"""
import os, signal, sys
from pathlib import Path
from coquill_engine import util

real = util._write_all
def write_then_die(fd, data):
    real(fd, data[: len(data) // 2])  # part of the lock record, then killed
    os.kill(os.getpid(), signal.SIGKILL)
util._write_all = write_then_die
with util.FileLock(Path(sys.argv[1]), command="set"):
    pass
"""


@pytest.mark.req("ENG-19", "ENG-5")
@pytest.mark.skipif(os.name != "posix", reason="needs SIGKILL")
def test_a_kill_while_taking_the_lock_does_not_lock_the_job_out(tmp_path):
    """A session killed while writing its lock record must not leave a lock
    the next command cannot judge (an empty or half-written record has no
    pid to check, so it would block the job for 10 minutes)."""
    from pathlib import Path as _P

    job = tmp_path / "a.job.json"
    engine = _P(__file__).resolve().parents[3] / "engine"
    env = dict(os.environ, PYTHONPATH=str(engine))
    proc = subprocess.run([sys.executable, "-B", "-c", KILL_IN_LOCK, str(job)], env=env)
    assert proc.returncode == -9
    with util.FileLock(job, command="set") as lock:  # at once: no LockedError
        assert lock.broken is None
