"""Finish across sessions (ENG-4, GEN-6): each step is a fresh interpreter
working on the job through the store, as the engine runs once per message.

Session 1 creates the job and stores the spike 1 answers (one missing).
Session 2 tries to render: refused, every gap listed, nothing new in the job
folder, the job file unchanged. Session 3 adds the answer. Session 4 renders,
then does what ``finish`` does (DESIGN.md §9.7): appends ``render`` events and
outputs, sets ``done``, writes the record, saves. Session 5 reloads and checks
the record against the job's own log. The ``finish`` command itself belongs
to package L; this proves the calls it makes into C3.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
PACK = REPO / "tests" / "corpus" / "spike1" / "pack"
NOW = "2026-12-01T09:30:00Z"

SESSION = r"""
import datetime as dt, json, sys
from pathlib import Path
from coquill_engine import paths, util
from coquill_engine.errors import CoquillError
from coquill_engine.job import events, store
from coquill_engine.schema.job import (
    JobStatus, ListItem, SourceKind, ValueEntry, ValueSource,
)
from coquill_engine.template.compiler import compile_pack
from coquill_engine.template.pack import load_pack
from coquill_engine.values.parse import parse_value

cmd = json.loads(sys.argv[1])
proj = paths.discover(cmd["root"])
pack = load_pack(cmd["pack"], [Path(cmd["root"]) / "templates"])
compiled = compile_pack(pack)
today = dt.date(2026, 12, 1)
out = {}

def put(job, name, text, turn):
    spec = compiled.fields[name]
    if isinstance(text, list):
        job.lists[name] = []
        for i, row in enumerate(text):
            fields = {}
            for a, x in row.items():
                r = parse_value(spec.item_fields[a], x, today=today)
                fields[a] = ValueEntry(r.value, x, ValueSource(SourceKind.ANSWERS))
            job.lists[name].append(ListItem(uid=f"{turn:04x}{i:04x}", fields=fields))
        events.append(job, "item_added", at=util.utc_now_iso(), turn=turn, path=name)
        return
    if isinstance(text, bool):
        value = text
    else:
        r = parse_value(spec, text, today=today)
        assert r.status == "ok", (name, r.reason)
        value = r.value
    entry = ValueEntry(value, str(text), ValueSource(SourceKind.ANSWERS, ref="answers"))
    ev = events.append(job, "value_set", at=util.utc_now_iso(), turn=turn,
                       path=name, entry=entry)
    entry.seq, entry.turn = ev.seq, turn
    job.scalars[name] = entry

if cmd["op"] == "start":
    job = store.create(proj, pack=pack.name, today="2026-12-01")
    job.template_sha256 = compiled.template.sha256
    job.overlay_sha256 = compiled.overlay.sha256
    for name, text in cmd["answers"].items():
        put(job, name, text, 1)
    with util.FileLock(paths.job_file(proj, job.job_id), command="start"):
        store.save(proj, job)
    out["job_id"] = job.job_id
elif cmd["op"] == "set":
    with store.open_job(proj, cmd["job"], command="set") as job:
        for name, text in cmd["answers"].items():
            put(job, name, text, cmd["turn"])
        store.save(proj, job)
elif cmd["op"] == "finish":
    from coquill_engine.render.record import write_record
    from coquill_engine.render.renderer import render_job
    with store.open_job(proj, cmd["job"], command="finish") as job:
        d = paths.job_dir(proj, job.job_id)
        try:
            res = render_job(job, compiled, pack.template, d, pdf=False)
        except CoquillError as exc:
            out["error"] = {"code": exc.code, "exit": int(exc.exit_code),
                            "gaps": exc.details.get("gaps")}
        else:
            at = util.utc_now_iso()
            for o in res.outputs:
                events.append(job, "render", at=at, path=o.path,
                              output_kind=o.kind, sha256=o.sha256)
            job.outputs.extend(res.outputs)
            job.status = JobStatus.DONE
            write_record(job, compiled, d)
            store.save(proj, job)
            out["outputs"] = [o.path for o in res.outputs]
job = store.load(proj, out.get("job_id") or cmd["job"])
out["status"] = job.status.value
out["events"] = len(job.events)
print(json.dumps(out))
"""


def session(root: Path, **cmd) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    cmd["root"] = str(root)
    proc = subprocess.run(
        [sys.executable, "-B", "-c", SESSION, json.dumps(cmd)],
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not p.name.endswith(".lock")
    }


@pytest.mark.req("ENG-4", "GEN-6", "D5", "D10")
def test_refused_finish_then_finish_with_record_across_sessions(tmp_path):
    root = tmp_path / "project"
    (root / "templates" / "consulting_agreement").mkdir(parents=True)
    pack_dir = root / "templates" / "consulting_agreement"
    shutil.copy(PACK / "consulting_agreement.docx", pack_dir)
    (pack_dir / "coquill.yaml").write_text(
        "coquill: 3\nfields:\n  compensation_amount: {type: money, currency: SGD}\n",
        encoding="utf-8",
    )
    (root / "output").mkdir()
    answers = json.loads((PACK / "answers_merlion_robotics.json").read_text())
    email = answers.pop("client_email")

    s1 = session(root, op="start", pack="consulting_agreement", answers=answers)
    job_id = s1["job_id"]
    job_dir = root / "output" / job_id
    before = snapshot(job_dir)

    s2 = session(root, op="finish", pack="consulting_agreement", job=job_id)
    assert s2["error"]["code"] == "E_INCOMPLETE" and s2["error"]["exit"] == 3
    assert s2["error"]["gaps"] == [
        {"field": "client_email", "reason": "missing", "detail": "Client email"}
    ]
    assert snapshot(job_dir) == before  # nothing written, job file unchanged
    assert s2["status"] == "collecting"

    session(
        root,
        op="set",
        pack="consulting_agreement",
        job=job_id,
        turn=2,
        answers={"client_email": email},
    )
    s4 = session(root, op="finish", pack="consulting_agreement", job=job_id)
    assert s4["status"] == "done"
    assert s4["outputs"] == [f"{job_id}.docx", f"{job_id}.txt"]
    files = sorted(snapshot(job_dir))
    assert files == sorted(
        [
            f"{job_id}.job.json",
            f"{job_id}.docx",
            f"{job_id}.txt",
            "record.md",
            "record.json",
        ]
    )

    rec = json.loads((job_dir / "record.json").read_text(encoding="utf-8"))
    stored = json.loads((job_dir / f"{job_id}.job.json").read_text(encoding="utf-8"))
    # the record was written before the render events' save: same log
    assert [e["seq"] for e in rec["events"]] == [e["seq"] for e in stored["events"]]
    assert rec["events"][-1]["kind"] == "render"
    assert {o["sha256"] for o in rec["outputs"]} == {
        o["sha256"] for o in stored["outputs"]
    }
    text = (job_dir / f"{job_id}.txt").read_text(encoding="utf-8")
    assert "Email: legal@merlionrobotics.example" in text
    assert "SGD 48,000.00" in text
