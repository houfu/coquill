"""WP-L replays: every command is a fresh interpreter (the real CLI), as the
engine runs once per message.

1. The interview chain ``start`` -> ``set`` -> ``finish`` -> ``signoff``
   through package D's real commands. Until D's ``start`` lands this test is
   skipped with that reason (it is not weakened: it runs unchanged then).
2. A scratch root (no connected folder, GEN-14): the job is built through
   the store and ``apply_body``, then ``finish`` refuses with gaps and later
   renders, and every job response carries ``deliver:`` with the job file.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
PACK = REPO / "tests" / "corpus" / "spike1" / "pack"
NOW = "2026-12-01T09:30:00Z"
OVERLAY = (
    "coquill: 3\nreview: required\nfields:\n"
    "  compensation_amount: {type: money, currency: SGD}\n"
)


def cli(root: Path, *argv: str, stdin: str = "") -> tuple[int, dict]:
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "coquill_engine", *argv, "--json"],
        input=stdin.encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=root,
        timeout=180,
    )
    assert b"Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def body(turn: int, answers: dict) -> str:
    lines = [f"!turn {turn}"]
    for name, value in answers.items():
        if isinstance(value, list):
            for row in value:
                for i, (attr, v) in enumerate(row.items()):
                    lines.append(f"{name}[{'+' if i == 0 else '-1'}].{attr}: {v}")
        elif isinstance(value, bool):
            word = "yes" if value else "no"
            lines += [f"!quote {name}: {word}", f"{name}: {word}"]
        else:
            lines.append(f"{name}: {value}")
    return "\n".join(lines + ["!end"]) + "\n"


def answers(**over) -> dict:
    data = json.loads((PACK / "answers_merlion_robotics.json").read_text())
    data.update(over)
    return {k: v for k, v in data.items() if v is not None}


def connected(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    pack = root / "templates" / "consulting_agreement"
    pack.mkdir(parents=True)
    (pack / "consulting_agreement.docx").write_bytes(
        (PACK / "consulting_agreement.docx").read_bytes()
    )
    (pack / "coquill.yaml").write_text(OVERLAY, encoding="utf-8")
    (root / "output").mkdir()
    return root


@pytest.mark.req("ENG-4", "GEN-10", "GEN-9")
def test_start_set_finish_signoff_through_the_real_commands(tmp_path):
    root = connected(tmp_path)
    code, start = cli(root, "start", "consulting_agreement", stdin="!end\n")
    if start.get("error") and start["error"]["code"] == "E_NOT_IMPLEMENTED":
        pytest.skip("package D's start is not built yet; this chain runs once it is")
    assert code == 0, start
    jid = start["job"]
    code, s1 = cli(root, "set", jid, stdin=body(2, answers(client_email=None)))
    assert code == 0, s1
    code, f1 = cli(root, "finish", jid, "--no-pdf")
    assert code == 3 and [g["field"] for g in f1["gaps"]] == ["client_email"]
    code, s2 = cli(
        root, "set", jid, stdin=body(3, {"client_email": "legal@merlion.example"})
    )
    assert code == 0, s2
    code, f2 = cli(root, "finish", jid, "--no-pdf")
    assert code == 0 and f2["state"] == "done"
    assert any(o["path"].endswith("_DRAFT.docx") for o in f2["outputs"])
    code, so = cli(root, "signoff", jid, stdin="by: A. Reviewer\n!end\n")
    assert code == 0 and not any("_DRAFT" in o["path"] for o in so["outputs"])


@pytest.mark.req("ENG-4", "GEN-14")
def test_scratch_root_finish_delivers_the_job_file(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    pack_dir = tmp_path / "upload" / "consulting_agreement"
    pack_dir.mkdir(parents=True)
    (pack_dir / "consulting_agreement.docx").write_bytes(
        (PACK / "consulting_agreement.docx").read_bytes()
    )
    (pack_dir / "coquill.yaml").write_text(
        "coquill: 3\nfields:\n  compensation_amount: {type: money, currency: SGD}\n",
        encoding="utf-8",
    )
    # session 1 (in a fresh interpreter): create the job through the store
    script = r"""
import json, sys
from coquill_engine import paths as P, util
from coquill_engine.commands.fill import new_unattended_job
from coquill_engine.job import store
from coquill_engine.job.apply import apply_body
from coquill_engine.job.setgrammar import parse_body
from coquill_engine.template.compiler import compile_pack
from coquill_engine.template.pack import load_pack
root, pack_dir, text = sys.argv[1], sys.argv[2], sys.argv[3]
paths = P.discover(root)
pack = load_pack(pack_dir, [])
compiled = compile_pack(pack)
job = new_unattended_job(paths, pack, compiled)
job.unattended = False
apply_body(job, compiled, parse_body(text, require_turn=True), now=util.utc_now_iso(), today="2026-12-01")
with util.FileLock(P.job_file(paths, job.job_id), command="start"):
    store.save(paths, job)
print(json.dumps({"job": job.job_id, "connected": paths.connected}))
"""
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            str(root),
            str(pack_dir),
            body(1, answers(client_email=None)),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    made = json.loads(proc.stdout)
    assert made["connected"] is False
    jid = made["job"]
    job_file = root / "output" / jid / f"{jid}.job.json"

    code, f1 = cli(root, "finish", jid, "--no-pdf")
    assert code == 3 and [g["field"] for g in f1["gaps"]] == ["client_email"]
    assert Path(f1["deliver"]).resolve() == job_file.resolve()
    stored = json.loads(job_file.read_text())
    stored_events = len(stored["events"])

    # session 3: the answer arrives (store + apply in a fresh interpreter)
    add = r"""
import sys
from coquill_engine import paths as P, util
from coquill_engine.job import store
from coquill_engine.job.apply import apply_body
from coquill_engine.job.setgrammar import parse_body
from coquill_engine.template.compiler import compile_pack
from coquill_engine.template.pack import load_pack
paths = P.discover(sys.argv[1])
with store.open_job(paths, sys.argv[2], command="set") as job:
    compiled = compile_pack(load_pack(job.pack_dir, []))
    apply_body(job, compiled, parse_body(sys.argv[3], require_turn=True), now=util.utc_now_iso(), today="2026-12-01")
    store.save(paths, job)
"""
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            add,
            str(root),
            jid,
            body(2, {"client_email": "legal@merlion.example"}),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    code, f2 = cli(root, "finish", jid, "--no-pdf")
    assert code == 0 and f2["state"] == "done"
    assert Path(f2["deliver"]).name == f"{jid}.job.json"
    final = json.loads(job_file.read_text())
    assert final["status"] == "done"
    assert len(final["events"]) > stored_events
    assert (root / "output" / jid / "record.md").is_file()
