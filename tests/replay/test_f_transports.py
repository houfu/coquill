"""The ``set`` transports end to end (ENG-19, GEN-2).

Each call is a fresh interpreter that opens the job through the store, reads
the body exactly as the ``set`` command will (``read_body`` -> ``decode`` ->
``parse_body`` -> ``check_turn`` -> ``apply_body`` -> ``record_turn`` ->
``save``) and prints what was stored. The interview command itself (package
D) is not used, so these replays prove the grammar and apply half.

Here-documents run through a real ``/bin/bash`` with the job's quoted
terminator. No PowerShell exists on this machine: the byte shapes PowerShell
produces (UTF-16 files, BOM-prefixed UTF-8, CRLF, ``?`` for non-ASCII text
piped through 5.1's ASCII ``$OutputEncoding``) are replayed through the file
transport instead. A real PowerShell 5.1 run is still owed (report 12 A1).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NOW = "2026-12-01T01:30:00Z"
BASH = "/bin/bash"

DRIVER = r"""
import json, sys
from pathlib import Path
sys.path[:0] = [sys.argv[1]]
import test_apply_fixtures as F
from coquill_engine import paths, util
from coquill_engine.errors import CoquillError
from coquill_engine.job import setgrammar, store, turns
from coquill_engine.job.apply import apply_body
from coquill_engine.job.state import view
from coquill_engine.schema._base import to_jsonable

cmd = json.loads(sys.argv[2])
proj = paths.discover(cmd["root"])
out = {}
if cmd["op"] == "create":
    job = store.create(proj, pack="nda", today=F.TODAY)
    with util.FileLock(paths.job_file(proj, job.job_id), command="start"):
        store.save(proj, job)
    out = {"job_id": job.job_id, "terminator": job.terminator,
           "inbox": str(paths.job_dir(proj, job.job_id) / "inbox")}
else:
    try:
        with store.open_job(proj, cmd["job"], command="set") as job:
            inbox = paths.job_dir(proj, job.job_id) / "inbox"
            in_file = Path(cmd["in"]) if cmd.get("in") else None
            raw, transport = setgrammar.read_body(sys.stdin.buffer, in_file, inbox=inbox)
            body = setgrammar.parse_body(setgrammar.decode(raw), require_turn=True)
            body.transport = transport
            setgrammar.consume_inbox_file(in_file, inbox)
            rec = turns.check_turn(job, body.turn, body.body_sha256)
            if rec is not None:
                out["replayed"] = True
                out["lines"] = rec.response["lines"]
            else:
                res = apply_body(job, F.nda(), body, now=F.NOW, today=F.TODAY)
                v = view(job, F.nda(), today=F.TODAY)
                resp = {"state": v.status.value, "lines": to_jsonable(res.lines)}
                turns.record_turn(job, body.turn, body.body_sha256,
                                  first_seq=res.first_seq, last_seq=res.last_seq,
                                  response=resp)
                store.save(proj, job)
                out["lines"] = resp["lines"]
                out["transport"] = transport
    except CoquillError as exc:
        out["error"] = exc.code
    job = store.load(proj, cmd["job"])
    out["values"] = {k: e.value for k, e in sorted(job.scalars.items())}
    out["entered"] = {k: e.entered for k, e in sorted(job.scalars.items())}
    out["states"] = {k: e.state.value for k, e in sorted(job.scalars.items())}
    out["events"] = len(job.events)
print("RESULT " + json.dumps(out, ensure_ascii=True))
"""


def _env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(
        PYTHONPATH=os.pathsep.join([str(REPO / "engine"), str(REPO / "vendor")]),
        COQUILL_NOW=NOW,
    )
    env.update(extra or {})
    return env


def _result(stdout: str) -> dict:
    line = next(ln for ln in stdout.splitlines() if ln.startswith("RESULT "))
    return json.loads(line[len("RESULT ") :])


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "templates").mkdir(parents=True)
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    return root, driver


def call(project, op: str, *, stdin: bytes = b"", env=None, **kw) -> dict:
    root, driver = project
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(driver),
            str(REPO / "tests" / "unit" / "job"),
            json.dumps(dict(root=str(root), op=op, **kw)),
        ],
        input=stdin,
        capture_output=True,
        env=_env(env),
        cwd=root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode()
    return _result(proc.stdout.decode("utf-8"))


def heredoc(project, job: dict, body: str, *, env=None) -> tuple[dict, str]:
    """Send ``body`` with ``set <job> <<'TERMINATOR'`` through real bash."""
    root, driver = project
    term = job["terminator"]
    args = json.dumps(dict(root=str(root), op="set", job=job["job_id"]))
    script = (
        f"'{sys.executable}' -B '{driver}' '{REPO / 'tests' / 'unit' / 'job'}' "
        f"'{args}' <<'{term}'\n{body}{term}\n"
    )
    path = root.parent / "send.sh"
    path.write_bytes(script.encode("utf-8"))
    proc = subprocess.run(
        [BASH, str(path)],
        capture_output=True,
        env=_env(env),
        cwd=root,
        timeout=120,
    )
    # bash's own exit status is not asserted: a broken here-document makes
    # bash run the leftover lines as commands (harmless ones here).
    return _result(proc.stdout.decode("utf-8")), proc.stderr.decode("utf-8", "replace")


LONG = ("The parties wish to explore a joint venture. " * 250)[:11_000]
BLOCK = "\n".join("  " + LONG[i : i + 100] for i in range(0, len(LONG), 100))
NAME = "Müller 東京 Пётр & Finch; $HOME `whoami` \\n 'quoted' \"too\""


def body(turn: int, name: str = NAME) -> str:
    return (
        f"!turn {turn}\n"
        f"counterparty_name: {name}\n"
        "purpose: |\n"
        f"{BLOCK}\n"
        "  END\n"
        "  !end\n"
        "counterparty_address: 1 Raffles Place, #20-01\n"
        "!end\n"
    )


def purpose_entered() -> str:
    """Exactly what was sent (``ValueEntry.entered``)."""
    return "".join(LONG[i : i + 100] + "\n" for i in range(0, len(LONG), 100)) + (
        "END\n!end"
    )


def purpose_expected() -> str:
    """The canonical value: text_block normalisation trims line ends (§8.4)."""
    return "\n".join(ln.rstrip() for ln in purpose_entered().split("\n"))


@pytest.mark.req("ENG-19", "GEN-2")
@pytest.mark.skipif(not Path(BASH).exists(), reason="no bash")
@pytest.mark.parametrize("locale", [None, "C"], ids=["utf8-locale", "LC_ALL=C"])
def test_bash_heredoc_carries_non_latin_long_and_end_lines_intact(project, locale):
    job = call(project, "create")
    env = {"LC_ALL": locale, "LANG": locale} if locale else None
    out, _ = heredoc(project, job, body(1), env=env)
    assert "error" not in out, out
    assert [ln["status"] for ln in out["lines"]] == ["accepted"] * 3
    assert out["values"]["counterparty_name"] == NAME
    assert out["values"]["purpose"] == purpose_expected()
    assert out["entered"]["purpose"] == purpose_entered()
    assert len(out["entered"]["purpose"]) > 11_000
    # the same here-document again is a replay, not a second application
    again, _ = heredoc(project, job, body(1), env=env)
    assert again.get("replayed") is True and again["events"] == out["events"]


@pytest.mark.req("ENG-19")
@pytest.mark.skipif(not Path(BASH).exists(), reason="no bash")
def test_bash_bare_terminator_line_is_refused_whole(project):
    job = call(project, "create")
    # the model forgot to indent a pasted paragraph that holds the terminator:
    # bash ends the here-document early and the body arrives without !end
    broken = (
        "!turn 1\ncounterparty_name: Baker\n"
        f"{job['terminator']}\n"
        "counterparty_address: harmless leftover\n"
        "!end\n"
    )
    out, stderr = heredoc(project, job, broken)
    assert out["error"] == "E_TRUNCATED"
    assert out["values"] == {}
    assert "counterparty_address" in stderr  # bash ran the leftover as a command


@pytest.mark.req("ENG-19", "GEN-2")
def test_file_transport_utf8_long_value_and_inbox_cleanup(project):
    job = call(project, "create")
    inbox = Path(job["inbox"])
    inbox.mkdir(parents=True, exist_ok=True)
    f = inbox / "turn1.txt"
    f.write_bytes(body(1).encode("utf-8"))
    out = call(project, "set", job=job["job_id"], **{"in": str(f)})
    assert out["transport"] == "file"
    assert out["values"]["counterparty_name"] == NAME
    assert out["values"]["purpose"] == purpose_expected()
    assert not f.exists()  # ingested from the inbox, then deleted
    elsewhere = project[0] / "body.txt"
    elsewhere.write_bytes(body(2, "Other").encode("utf-8"))
    out = call(project, "set", job=job["job_id"], **{"in": str(elsewhere)})
    assert out["values"]["counterparty_name"] == "Other"
    assert elsewhere.exists()  # never deleted outside the inbox


# --- PowerShell byte shapes, through --in ---------------------------------------


@pytest.mark.req("ENG-19")
@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le"], ids=["bom", "no-bom"])
def test_utf16_file_as_powershell_51_writes_is_refused(project, encoding):
    job = call(project, "create")
    f = project[0] / f"ps-{encoding}.txt"
    f.write_bytes(body(1).replace("\n", "\r\n").encode(encoding))
    out = call(project, "set", job=job["job_id"], **{"in": str(f)})
    assert out["error"] == "E_ENCODING" and out["values"] == {}


@pytest.mark.req("ENG-19")
def test_bom_utf8_with_crlf_as_powershell_7_writes_arrives_intact(project):
    job = call(project, "create")
    f = project[0] / "ps7.txt"
    f.write_bytes(b"\xef\xbb\xbf" + body(1).replace("\n", "\r\n").encode("utf-8"))
    out = call(project, "set", job=job["job_id"], **{"in": str(f)})
    assert out["values"]["counterparty_name"] == NAME
    assert out["values"]["purpose"] == purpose_expected()
    # the same body with LF line ends (a retry from bash) replays
    out2 = call(project, "set", job=job["job_id"], stdin=body(1).encode("utf-8"))
    assert out2.get("replayed") is True


@pytest.mark.req("ENG-19")
def test_ascii_mangled_text_is_flagged_for_confirmation(project):
    """5.1 pipes ``Müller 東京`` as ``M?ller ??``: valid UTF-8, so it cannot be
    refused; the value is held as needs-confirm with an encoding warning."""
    job = call(project, "create")
    f = project[0] / "mangled.txt"
    f.write_bytes(body(1, "M?ller ??").replace("\n", "\r\n").encode("ascii"))
    out = call(project, "set", job=job["job_id"], **{"in": str(f)})
    line = next(ln for ln in out["lines"] if ln["path"] == "counterparty_name")
    assert line["status"] == "confirm"
    assert "encoding" in line["reason"] and "--in" in line["reason"]
    assert out["states"]["counterparty_name"] == "needs_confirm"


@pytest.mark.req("ENG-19")
def test_file_with_bare_terminator_line_is_refused(project):
    job = call(project, "create")
    f = project[0] / "term.txt"
    f.write_bytes(
        f"!turn 1\ncounterparty_name: A\n{job['terminator']}\n!end\n".encode()
    )
    out = call(project, "set", job=job["job_id"], **{"in": str(f)})
    assert out["error"] == "E_GRAMMAR" and out["values"] == {}
