"""Store-side replays across sessions (GEN-7, GEN-14, T3).

Each "session" is a fresh interpreter that discovers the project folder,
works on the job through the store and exits, as the engine does once per
user message. The interview commands (package D) are not used here: these
replays prove the store's part, so they run before `start` and `set` exist.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[2] / "engine"
NOW = "2026-12-01T09:30:00Z"

SESSION = r"""
import json, sys
from pathlib import Path
from coquill_engine import paths, util
from coquill_engine.job import events, store
from coquill_engine.schema.job import SourceKind, ValueEntry, ValueSource

written = []
real_atomic_write = util.atomic_write
def recording_atomic_write(path, data):
    written.append(str(Path(path).resolve()))
    real_atomic_write(path, data)
util.atomic_write = recording_atomic_write

cmd = json.loads(sys.argv[1])
proj = paths.discover(cmd["root"])
out = {"connected": proj.connected}

def record(job, answers, turn):
    for name, text in answers.items():
        entry = ValueEntry(value=text, entered=text, source=ValueSource(SourceKind.USER))
        ev = events.append(job, "value_set", at=util.utc_now_iso(), turn=turn,
                           path=name, entry=entry)
        entry.seq, entry.turn = ev.seq, turn
        job.scalars[name] = entry

if cmd["op"] == "start":
    job = store.create(proj, pack=cmd["pack"], today="2026-12-01")
    record(job, cmd["answers"], 1)
    with util.FileLock(paths.job_file(proj, job.job_id), command="start"):
        store.save(proj, job)
    out["job_id"] = job.job_id
elif cmd["op"] == "set":
    with store.open_job(proj, cmd["job"], command="set") as job:
        record(job, cmd["answers"], cmd["turn"])
        store.save(proj, job)
elif cmd["op"] == "resume":
    job = store.import_job_file(proj, Path(cmd["file"]))
    out["job_id"] = job.job_id
job = store.load(proj, out.get("job_id") or cmd["job"])
out["values"] = {k: v.value for k, v in sorted(job.scalars.items())}
out["events"] = len(job.events)
out["deliver"] = str(paths.job_file(proj, job.job_id))
out["written"] = written
print(json.dumps(out))
"""


def session(**cmd) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=str(ENGINE), COQUILL_NOW=NOW)
    proc = subprocess.run(
        [sys.executable, "-B", "-c", SESSION, json.dumps(cmd)],
        capture_output=True,
        text=True,
        env=env,
        cwd=cmd["root"],
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def snapshot(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


@pytest.mark.req("GEN-14", "GEN-7", "ENG-5")
def test_no_folder_interview_resumes_from_the_attached_job_file(tmp_path):
    first_root = tmp_path / "session1"  # an empty sandbox: no connected folder
    first_root.mkdir()
    s1 = session(
        root=str(first_root),
        op="start",
        pack="consulting_agreement",
        answers={"client_name": "Merlion Robotics Pte. Ltd."},
    )
    assert s1["connected"] is False
    assert (first_root / ".coquill" / "scratch").is_file()
    # start created output/: the root must stay scratch on every later call.
    s2 = session(
        root=str(first_root),
        op="set",
        job=s1["job_id"],
        turn=2,
        answers={"consultant_name": "Priya Raman", "fee": "S$ 12,000"},
    )
    assert s2["connected"] is False
    delivered = Path(s2["deliver"])  # handed to the user at the stage end

    # A later conversation in a fresh sandbox: the user attaches the file.
    later_root = tmp_path / "session2"
    later_root.mkdir()
    attached = later_root / "uploads" / delivered.name
    attached.parent.mkdir()
    attached.write_bytes(delivered.read_bytes())
    s3 = session(root=str(later_root), op="resume", file=str(attached))
    assert s3["connected"] is False
    assert (
        s3["values"]
        == s2["values"]
        == {
            "client_name": "Merlion Robotics Pte. Ltd.",
            "consultant_name": "Priya Raman",
            "fee": "S$ 12,000",
        }
    )
    assert s3["events"] == s2["events"]
    s4 = session(
        root=str(later_root),
        op="set",
        job=s3["job_id"],
        turn=3,
        answers={"governing_law": "Singapore"},
    )
    assert s4["values"]["fee"] == "S$ 12,000" and s4["events"] == s3["events"] + 1


@pytest.mark.req("GEN-7", "ENG-5")
def test_connected_folder_interview_resumes_in_a_later_session(tmp_path):
    root = tmp_path / "project"
    (root / "templates").mkdir(parents=True)
    s1 = session(root=str(root), op="start", pack="NDA", answers={"party": "Acme"})
    assert s1["connected"] is True
    s2 = session(
        root=str(root), op="set", job=s1["job_id"], turn=2, answers={"term": "2 years"}
    )
    # Nothing recorded is lost when the session that recorded it is gone.
    s3 = session(root=str(root), op="load", job=s1["job_id"])
    assert s3["values"] == s2["values"] == {"party": "Acme", "term": "2 years"}
    assert not (root / ".coquill").exists()


@pytest.mark.req("T3", "GEN-14")
def test_the_store_writes_only_where_it_may(tmp_path):
    """T3 allow-list: the job folder and the scratch marker (store-side), every
    state file through util.atomic_write, nothing left in the project root."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "client_letter.pdf").write_bytes(b"%PDF")
    before = snapshot(root)
    s1 = session(root=str(root), op="start", pack="NDA", answers={"party": "Acme"})
    s2 = session(root=str(root), op="set", job=s1["job_id"], turn=2, answers={"a": "b"})
    created = snapshot(root) - before
    job_folder = f"output/{s1['job_id']}/"
    assert created == {".coquill/scratch", job_folder + f"{s1['job_id']}.job.json"}
    assert (
        snapshot(root) >= before
        and (root / "client_letter.pdf").read_bytes() == b"%PDF"
    )
    for s in (s1, s2):
        for path in s["written"]:
            rel = Path(path).relative_to(root.resolve()).as_posix()
            assert rel in created, rel
    # The marker and both saves of the job file went through atomic_write.
    assert sorted({Path(p).name for p in s1["written"] + s2["written"]}) == [
        f"{s1['job_id']}.job.json",
        "scratch",
    ]
