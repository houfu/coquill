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
