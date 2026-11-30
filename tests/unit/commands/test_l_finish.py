"""``finish`` through the real CLI (ENG-4, GEN-4, ENG-2, GEN-9, GEN-13,
ENG-14, GEN-6)."""

from __future__ import annotations

import json

import pytest

from l_helpers import answers_body, merlion

RULES = """coquill: 3
fields:
  fee: {type: money, currency: SGD}
rules:
  - id: fee_cap
    check: fee <= 100000
    message: "Fees over SGD 100,000 need partner approval."
    severity: escalate
"""


CA_OVERLAY_REVIEW = (
    "coquill: 3\nreview: required\nfields:\n"
    "  compensation_amount: {type: money, currency: SGD}\n"
)


def started(project, **over):
    project.consulting()
    return project.job("consulting_agreement", answers_body(merlion(**over)))


@pytest.mark.req("ENG-4", "D5")
def test_finish_exits_3_and_lists_every_gap_writing_nothing(project):
    jid = started(project, client_email=None, consultant_name=None, payment_terms=None)
    project.set(jid, "!turn 2\n!pending governing_law: client to confirm\n!end\n")
    before = project.snapshot()
    r = project.cli("finish", jid, "--review-copy")
    assert r.code == 3
    assert r.out.startswith(f"state: collecting  mode: interview  job: {jid}")
    gaps = r.lines("gaps")
    assert gaps == [
        "client_email: missing (Client email)",
        "consultant_name: missing (Consultant name)",
        "payment_terms: missing (Payment terms)",
        "governing_law: pending (Governing law)",
    ]
    assert project.snapshot() == before  # job file and folder unchanged
    j = project.json("finish", jid)
    assert j.code == 3 and j.data["exit_code"] == 3
    assert [(g["field"], g["reason"]) for g in j.data["gaps"]] == [
        ("client_email", "missing"),
        ("consultant_name", "missing"),
        ("payment_terms", "missing"),
        ("governing_law", "pending"),
    ]
    assert project.snapshot() == before


@pytest.mark.req("GEN-4")
def test_a_suggested_value_blocks_finish_until_confirmed(project):
    jid = started(project, governing_law=None)
    project.set(jid, "!turn 2\n!from suggested\ngoverning_law: Singapore\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 3
    gaps = r.lines("gaps")
    assert len(gaps) == 1 and gaps[0].startswith("governing_law: confirm"), gaps
    project.set(jid, "!turn 3\n!confirm governing_law\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 0, r.out
    assert r.out.startswith("state: done")


@pytest.mark.req("ENG-2")
def test_escalate_rule_blocks_finish_until_acked_through_set(project):
    project.simple("fees", ["Fee: {{ fee }}"], RULES)
    jid = project.job("fees", "!turn 1\nfee: SGD 250,000\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 3
    assert r.lines("gaps")[0].startswith("fee_cap: ack")
    project.set(jid, "!turn 2\n!ack fee_cap: the partner approved it\n!end\n")
    r = project.json("finish", jid, "--no-pdf")
    assert r.code == 0, r.out
    assert any(f["code"] == "RUL001" for f in r.data["findings"])
    rec = json.loads((project.job_dir(jid) / "record.json").read_text())
    assert rec["acknowledgements"][0]["rule_id"] == "fee_cap"
    assert "the partner approved it" in (rec["acknowledgements"][0]["quote"] or "")


@pytest.mark.req("ENG-4", "GEN-6")
def test_finish_renders_records_and_marks_the_job_done(project):
    jid = started(project)
    r = project.json("finish", jid, "--no-pdf")
    assert r.code == 0 and r.data["state"] == "done"
    kinds = {o["kind"]: o for o in r.data["outputs"]}
    assert set(kinds) == {"docx", "txt", "record"}
    assert kinds["docx"]["path"] == f"output/{jid}/{jid}.docx"
    assert kinds["docx"]["draft"] is False
    for o in kinds.values():
        assert (project.root / o["path"]).is_file()
    job = project.load(jid)
    assert job.status.value == "done"
    renders = [e for e in job.events if e.kind == "render"]
    assert {e.data["output_kind"] for e in renders} == {"docx", "txt"}
    assert {o.kind for o in job.outputs} == {"docx", "txt"}
    assert any(w.code == "OUT002" for w in job.warnings)
    rec = json.loads((project.job_dir(jid) / "record.json").read_text())
    assert [e["seq"] for e in rec["events"]] == [e.seq for e in job.events]
    assert (
        "Email: legal@merlionrobotics.example"
        in (project.job_dir(jid) / f"{jid}.txt").read_text()
    )
    again = project.cli("finish", jid)
    assert again.code == 12  # done: reopen first


@pytest.mark.req("GEN-9")
def test_review_required_pack_outputs_are_draft_named(project):
    project.consulting(CA_OVERLAY_REVIEW)
    jid = project.job("consulting_agreement", answers_body(merlion()))
    r = project.json("finish", jid, "--no-pdf")
    assert r.code == 0
    docx = next(o for o in r.data["outputs"] if o["kind"] == "docx")
    assert docx["path"].endswith(f"{jid}_DRAFT.docx") and docx["draft"] is True
    assert any(
        c["name"] == "signoff" and f"signoff {jid}" in c["detail"]
        for c in r.data["checks"]
    )


@pytest.mark.req("GEN-9")
def test_packs_without_review_are_final_when_rendered(project):
    jid = started(project)
    r = project.json("finish", jid, "--no-pdf")
    names = [o["path"] for o in r.data["outputs"]]
    assert not any("_DRAFT" in n for n in names)


@pytest.mark.req("ENG-3", "D5")
def test_draft_finish_prints_pending_markers_and_keeps_collecting(project):
    jid = started(project, client_email=None)
    r = project.cli("finish", jid, "--draft", "--no-pdf")
    assert r.code == 0, r.out
    assert r.out.startswith("state: collecting")
    txt = project.job_dir(jid) / f"{jid}_DRAFT.txt"
    assert "Email: [PENDING: Client email]" in txt.read_text()
    assert project.load(jid).status.value == "collecting"


@pytest.mark.req("GEN-13")
def test_review_copy_is_written_beside_the_real_output(project):
    jid = started(project)
    r = project.json("finish", jid, "--no-pdf", "--review-copy")
    kinds = {o["kind"]: o["path"] for o in r.data["outputs"]}
    assert kinds["review_docx"] == f"output/{jid}/{jid}.review.docx"
    assert (project.root / kinds["review_docx"]).is_file()
    assert (project.root / kinds["docx"]).is_file()


@pytest.mark.req("ENG-14")
def test_pdf_failure_is_a_handoff_line_and_the_word_output_stands(
    project, monkeypatch, capsys
):
    from coquill_engine import cli
    from coquill_engine.word import pdf

    jid = started(project)
    monkeypatch.setattr(pdf, "find_soffice", lambda: None)
    code = cli.main(["finish", jid, "--project", str(project.root)])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("state: done")
    handoff = [ln for ln in out.splitlines() if ln.startswith("handoff: ")]
    assert len(handoff) == 1 and "pdf" in handoff[0]
    assert f"{jid}.docx" in handoff[0]
    assert (project.job_dir(jid) / f"{jid}.docx").is_file()
    assert "checks: pdf warn" in out


@pytest.mark.req("ENG-4", "ENG-3")
def test_a_failed_render_keeps_every_answer_and_writes_no_output(project):
    project.simple("broken", ["Client {{ client_name }} {{ '{{ x }}' }}"])
    jid = project.job("broken", "!turn 1\nclient_name: Acme\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 11
    assert "OUT001" in r.out
    job = project.load(jid)
    assert job.scalars["client_name"].value == "Acme"
    assert job.events[-1].kind == "render_failed"
    assert sorted(p.name for p in project.job_dir(jid).iterdir()) == [f"{jid}.job.json"]


@pytest.mark.req("GEN-6", "ENG-7")
def test_template_changed_since_start_warns_and_the_record_says_so(project):
    from l_helpers import make_docx

    d = project.simple("note", ["Dear {{ client_name }},"])
    jid = project.job("note", "!turn 1\nclient_name: Acme\n!end\n")
    make_docx(d / "note.docx", ["Dear {{ client_name }}, thank you."])
    r = project.json("finish", jid, "--no-pdf")
    assert r.code == 0
    assert any(f["code"] == "OVL005" for f in r.data["findings"])
    rec = json.loads((project.job_dir(jid) / "record.json").read_text())
    assert [w["code"] for w in rec["needs_review_warnings"]] == ["OVL005"]
    assert any(e["kind"] == "status_warning" for e in rec["events"])


@pytest.mark.req("ENG-4")
def test_finish_refuses_an_authoring_id_and_an_unknown_job(project):
    project.consulting()
    assert project.cli("finish", "author/nda").code == 7
    assert project.cli("finish", "nda_2026-11-29_01").code == 6
