"""A command never waits forever on a standard input that is open but idle
(the verifier's ``start`` / ``find "<request>"`` hang). ``start`` and ``set``
refuse after a bounded wait (exit 5, nothing created or applied), so no body
can be dropped; ``find`` with its argument answers at once."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest


def _idle(eng, *args):
    argv = [
        sys.executable,
        "-B",
        "-m",
        "coquill_engine",
        *args,
        "--project",
        str(eng.root),
    ]
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,  # open, never written, never closed
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=eng.env(),
    )
    t0 = time.monotonic()
    try:  # not communicate(): it would close stdin, which is an EOF
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise AssertionError(f"{args} waited on an idle stdin")
    took = time.monotonic() - t0
    out = proc.stdout.read()
    proc.stdin.close()
    proc.stdout.close()
    proc.stderr.close()
    return proc.returncode, out.decode("utf-8"), took


@pytest.mark.req("ENG-19")
def test_idle_stdin_is_refused_not_waited_on(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small", body="!from user\nclient_name: X\n!end\n").job

    code, out, took = _idle(eng, "start", "small")
    assert code == 5 and took < 20
    assert "no body arrived on standard input within 5 seconds" in out
    assert sorted(p.name for p in (root / "output").iterdir()) == [job]

    code, out, took = _idle(eng, "set", job)
    assert code == 5 and "nothing was applied" in out

    code, out, took = _idle(eng, "find", "services agreement")
    assert code == 0 and took < 10
    assert "match: exact" in out

    # a closed (empty) stdin is an empty body, read at once
    r = eng("start", "small", body="")
    assert r.state == "collecting"


def _spawn(eng, *args):
    argv = [
        sys.executable,
        "-B",
        "-m",
        "coquill_engine",
        *args,
        "--project",
        str(eng.root),
    ]
    return subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=eng.env(),
    )


def _finish(proc, t0, limit=20):
    try:
        proc.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise AssertionError("waited on stdin without limit")
    took = time.monotonic() - t0
    out = proc.stdout.read().decode("utf-8")
    proc.stdin.close()
    proc.stdout.close()
    proc.stderr.close()
    return proc.returncode, out, took


@pytest.mark.req("ENG-19")
@pytest.mark.parametrize("which", ["set", "start"])
def test_partial_body_then_silence_is_refused_whole(tmp_path, d_kit, which):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small", body="!from user\nclient_name: X\n!end\n").job
    before = sorted(p.name for p in (root / "output").iterdir())
    events = (root / "output" / job / f"{job}.job.json").read_bytes()
    if which == "set":
        proc, part = _spawn(eng, "set", job), b"!turn 2\nprovider_name: Acme\n"
    else:
        proc, part = _spawn(eng, "start", "small"), b"!from user\nclient_name: Y\n"
    t0 = time.monotonic()
    proc.stdin.write(part)  # first bytes, then the pipe stays open, no !end
    proc.stdin.flush()
    code, out, took = _finish(proc, t0)
    assert took < 7.5
    assert code == 5, out
    assert "E_TRUNCATED" in out
    assert sorted(p.name for p in (root / "output").iterdir()) == before
    assert (root / "output" / job / f"{job}.job.json").read_bytes() == events


@pytest.mark.req("ENG-19")
def test_slow_but_steady_body_is_accepted(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    job = eng("start", "small").job
    proc = _spawn(eng, "set", job)
    t0 = time.monotonic()
    for line in (
        b"!turn 2\n",
        b"client_name: Slow\n",
        b"provider_name: Steady\n",
        b"!end\n",
    ):
        proc.stdin.write(line)
        proc.stdin.flush()
        time.sleep(3)  # each pause under the bound; the whole well over it
    code, out, took = _finish(proc, t0)
    assert code == 0, out
    assert took > 9
    assert "accepted: client_name; provider_name" in out
