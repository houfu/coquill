"""``signoff`` (GEN-10, GEN-9), ``doctor`` (ENG-12, ENG-9, GEN-14) and
``purge`` (ENG-21) through the real CLI."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from l_helpers import CORPUS, ENGINE, NOW, VENDOR, answers_body, merlion

REVIEW = (
    "coquill: 3\nreview: required\nfields:\n"
    "  compensation_amount: {type: money, currency: SGD}\n"
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finished(project, overlay=REVIEW):
    project.consulting(overlay)
    jid = project.job("consulting_agreement", answers_body(merlion()))
    r = project.cli("finish", jid, "--no-pdf", "--review-copy")
    assert r.code == 0, r.out
    return jid


@pytest.mark.req("GEN-10", "GEN-9")
def test_signoff_records_reviewer_time_hash_and_renames_to_final(project):
    jid = finished(project)
    d = project.job_dir(jid)
    draft = {p.name: sha(p) for p in d.iterdir() if "_DRAFT" in p.name}
    assert set(draft) == {
        f"{jid}_DRAFT.docx",
        f"{jid}_DRAFT.txt",
        f"{jid}_DRAFT.review.docx",
    }
    r = project.json("signoff", jid, stdin="by: A. Reviewer & Partners\n!end\n")
    assert r.code == 0, r.out
    assert r.data["state"] == "done"
    final = {p.name: sha(p) for p in d.iterdir() if p.suffix in (".docx", ".txt")}
    assert final == {name.replace("_DRAFT", ""): h for name, h in draft.items()}
    job = project.load(jid)
    assert job.signoff.by == "A. Reviewer & Partners"
    assert job.signoff.at == NOW
    assert job.signoff.output_path == f"{jid}.docx"
    assert job.signoff.output_sha256 == draft[f"{jid}_DRAFT.docx"]  # bytes unchanged
    assert job.events[-1].kind == "signoff"
    assert all(not o.draft and "_DRAFT" not in o.path for o in job.outputs)
    md = (d / "record.md").read_text()
    assert f"Signed off by A. Reviewer & Partners at {NOW}: {jid}.docx" in md
    # nothing is marked inside the document: same bytes, no reviewer name
    import zipfile

    with zipfile.ZipFile(d / f"{jid}.docx") as z:
        assert not any(b"A. Reviewer" in z.read(n) for n in z.namelist())
    again = project.json("signoff", jid, stdin="by: A. Reviewer & Partners\n!end\n")
    assert again.code == 0 and again.data["replayed"] is True
    other = project.cli("signoff", jid, stdin="by: Someone Else\n!end\n")
    assert other.code == 12


@pytest.mark.req("GEN-10")
def test_signoff_body_wins_and_the_argument_is_used_only_without_one(project):
    jid = finished(project)
    r = project.cli("signoff", jid, "--by", "Arg Name", stdin="by: Body Name\n!end\n")
    assert r.code == 0
    assert project.load(jid).signoff.by == "Body Name"
    project2 = type(project)(project.root.parent / "second")
    jid2 = finished(project2)
    r = project2.cli("signoff", jid2, "--by", "Arg Name")
    assert r.code == 0
    assert project2.load(jid2).signoff.by == "Arg Name"
    assert project2.cli("signoff", jid2, stdin="by: X\n").code == 5  # no !end


@pytest.mark.req("GEN-10", "GEN-9")
def test_signoff_refuses_packs_without_review_and_unfinished_jobs(project):
    from l_helpers import CA_OVERLAY

    jid = finished(project, overlay=CA_OVERLAY)
    assert project.cli("signoff", jid, stdin="by: A\n!end\n").code == 12
    project.consulting(REVIEW, name="other")
    jid2 = project.job("other", answers_body(merlion(client_email=None)))
    r = project.cli("finish", jid2, "--draft", "--no-pdf")
    assert r.code == 0
    r = project.cli("signoff", jid2, stdin="by: A\n!end\n")
    assert r.code == 12  # a [PENDING] draft is never signed off
    assert project.cli("signoff", jid2).code == 2  # no reviewer given at all


# --- doctor -------------------------------------------------------------------

HIDE_LXML = r"""
import sys
class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name == "lxml" or name.startswith("lxml."):
            raise ModuleNotFoundError("No module named 'lxml'", name=name)
        return None
sys.meta_path.insert(0, Blocker())
from coquill_engine.cli import main
sys.exit(main(sys.argv[1:]))
"""


def doctor_without_lxml(project, *argv):
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    return subprocess.run(
        [sys.executable, "-B", "-c", HIDE_LXML, "doctor", *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=project.root,
        timeout=60,
    )


@pytest.mark.req("ENG-12")
def test_doctor_with_lxml_hidden_names_it_and_says_word_cannot_be_read(project):
    proc = doctor_without_lxml(project)
    assert proc.returncode == 10, proc.stdout + proc.stderr
    out = proc.stdout
    assert out.startswith("state: info  mode: admin")
    assert (
        "checks: lxml fail: lxml is not available: Word templates cannot be read" in out
    )
    assert "Word templates cannot be read" in out
    for mod in ("docx", "docxtpl"):
        line = next(ln for ln in out.splitlines() if ln.startswith(f"checks: {mod} "))
        assert line.startswith(f"checks: {mod} fail: ") and "lxml" in line, line
        assert "ok" not in line.split(":")[0]
    data = json.loads(doctor_without_lxml(project, "--json").stdout)
    assert data["exit_code"] == 10
    assert data["payload"]["can_read_word"] is False
    assert "lxml" in [
        c["name"] for c in data["payload"]["checks"] if c["status"] == "fail"
    ]


@pytest.mark.req("ENG-12", "GEN-14", "ENG-14")
def test_doctor_reports_environment_and_folder(project, tmp_path):
    project.consulting()
    r = project.json("doctor")
    assert r.code == 0
    p = r.data["payload"]
    assert p["folder"] == "connected" and p["can_read_word"] and p["can_render"]
    names = {c["name"] for c in p["checks"]}
    assert {"python", "engine", "lxml", "docx", "docxtpl", "soffice", "folder"} <= names
    soffice = next(c for c in p["checks"] if c["name"] == "soffice")
    assert p["can_pdf"] is (soffice["status"] == "ok")
    empty = tmp_path / "empty"
    empty.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "coquill_engine", "doctor", "--json"],
        capture_output=True,
        text=True,
        env=env,
        cwd=empty,
        timeout=60,
    )
    data = json.loads(proc.stdout)
    assert data["payload"]["folder"] == "scratch"
    folder = next(c for c in data["payload"]["checks"] if c["name"] == "folder")
    assert "scratch" in folder["detail"] and "marker present" in folder["detail"]


@pytest.mark.req("ENG-9")
def test_doctor_refuses_the_v3_invoice_pack_with_the_eng9_message(project):
    shutil.copytree(
        CORPUS / "v3_packs" / "invoice", project.root / "templates" / "invoice"
    )
    r = project.cli("doctor")
    assert r.code == 9  # refused, as lint refuses it
    line = next(
        ln for ln in r.out.splitlines() if ln.startswith("checks: pack invoice")
    )
    assert line == (
        "checks: pack invoice fail: PCK003 invoice.html is a HTML template. "
        "CoQuill v4 reads Word templates only."
    )


# --- purge --------------------------------------------------------------------


@pytest.mark.req("ENG-21")
def test_purge_lists_then_removes_every_file_of_a_job(project):
    jid = finished(project)
    (project.job_dir(jid) / "inbox").mkdir()
    (project.job_dir(jid) / "inbox" / "body.txt").write_text("x")
    before = project.snapshot()
    r = project.cli("purge", jid)
    assert r.code == 0
    listed = r.lines("outputs")
    assert all(ln.startswith("would_remove ") for ln in listed)
    assert f"would_remove output/{jid}/inbox/body.txt" in listed
    assert project.snapshot() == before
    r = project.cli("purge", jid, "--yes")
    assert r.code == 0
    assert not project.job_dir(jid).exists()
    assert not any(jid in str(p) for p in project.root.rglob("*"))


@pytest.mark.req("ENG-21")
def test_purge_removes_an_authoring_workspace(project):
    ws = project.root / "authoring" / "nda"
    (ws / "sources").mkdir(parents=True)
    (ws / "workspace.json").write_text("{}")
    (ws / "sources" / "src1.docx").write_bytes(b"x")
    r = project.cli("purge", "author/nda", "--yes")
    assert r.code == 0, r.out
    assert not ws.exists()
    assert project.cli("purge", "author/nda").code == 6
    assert project.cli("purge", "../etc").code == 2


# --- signoff never waits without limit on stdin --------------------------------


def _popen(project, *argv):
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW)
    return subprocess.Popen(
        [sys.executable, "-B", "-m", "coquill_engine", *argv],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=project.root,
    )


@pytest.mark.req("GEN-10", "ENG-19")
def test_signoff_on_an_idle_stdin_refuses_instead_of_waiting(project):
    import time

    jid = finished(project)
    start = time.monotonic()
    p = _popen(project, "signoff", jid)  # stdin open, nothing sent
    try:
        code = p.wait(timeout=20)
    finally:
        if p.poll() is None:
            p.kill()
    assert code == 5 and time.monotonic() - start < 15
    assert project.load(jid).signoff is None
    q = _popen(project, "signoff", jid, "--by", "Arg Name")  # idle stdin + --by
    try:
        assert q.wait(timeout=20) == 0
    finally:
        if q.poll() is None:
            q.kill()
        q.stdin.close()
    assert project.load(jid).signoff.by == "Arg Name"
    p.stdin.close()


@pytest.mark.req("GEN-10")
def test_signoff_accepts_a_slow_body_in_pieces_without_waiting_for_eof(project):
    import time

    jid = finished(project)
    p = _popen(project, "signoff", jid)
    try:
        p.stdin.write(b"by: Slow ")
        p.stdin.flush()
        time.sleep(3)
        p.stdin.write(b"Reviewer\n!end\n")
        p.stdin.flush()  # the stream stays open: no EOF is sent
        assert p.wait(timeout=15) == 0
    finally:
        if p.poll() is None:
            p.kill()
        p.stdin.close()
    assert project.load(jid).signoff.by == "Slow Reviewer"
