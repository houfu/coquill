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
    again = project.json("finish", jid, "--no-pdf")
    assert again.code == 0 and again.data["replayed"] is True  # a retry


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


# --- second verifier round ------------------------------------------------------


@pytest.mark.req("ENG-4", "ENG-19")
def test_finish_on_a_done_job_is_a_replay_with_the_same_outputs(project):
    jid = started(project)
    first = project.json("finish", jid, "--no-pdf")
    assert first.code == 0
    before = project.snapshot()
    again = project.json("finish", jid, "--no-pdf")
    assert again.code == 0 and again.data["state"] == "done"
    assert again.data["replayed"] is True
    assert again.data["outputs"] == first.data["outputs"]
    assert project.snapshot() == before  # nothing rendered, nothing written
    text = project.cli("finish", jid)
    assert text.code == 0 and "replayed:" in text.out and "reopen" not in text.out


@pytest.mark.req("GEN-6", "GEN-9")
def test_record_lists_what_is_on_disk_after_a_draft_then_a_final_render(project):
    project.consulting(CA_OVERLAY_REVIEW)
    jid = project.job("consulting_agreement", answers_body(merlion(client_email=None)))
    assert project.cli("finish", jid, "--draft", "--no-pdf").code == 0
    project.set(jid, "!turn 2\nclient_email: legal@merlion.example\n!end\n")
    assert project.cli("finish", jid, "--no-pdf").code == 0
    d = project.job_dir(jid)
    rec = json.loads((d / "record.json").read_text())
    import hashlib

    for o in rec["outputs"]:
        disk = hashlib.sha256((d / o["path"]).read_bytes()).hexdigest()
        assert o["sha256"] == disk and o["on_disk"] == "ok"
        assert o["pending_markers"] is False and o["render_seq"]
    assert len({o["path"] for o in rec["outputs"]}) == len(rec["outputs"])
    replaced = rec["superseded_outputs"]
    assert {o["path"] for o in replaced} == {f"{jid}_DRAFT.docx", f"{jid}_DRAFT.txt"}
    md = (d / "record.md").read_text()
    assert f"- replaced: an earlier {jid}_DRAFT.docx" in md
    assert "[PENDING] markers" not in md.split("## Outputs")[1].split("- replaced")[0]


@pytest.mark.req("ENG-2")
def test_an_acknowledgement_does_not_cover_a_changed_value(project):
    project.simple("fees", ["Fee: {{ fee }}"], RULES)
    jid = project.job("fees", "!turn 1\nfee: SGD 2,000,000\n!end\n")
    project.set(jid, "!turn 2\n!ack fee_cap: partner approved two million\n!end\n")
    project.set(jid, "!turn 3\nfee: SGD 3,000,000\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 3 and r.lines("gaps")[0].startswith("fee_cap: ack")
    project.set(jid, "!turn 4\n!ack fee_cap: three million is approved too\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 0, r.out
    md = (project.job_dir(jid) / "record.md").read_text()
    assert "three million is approved too" in md
    # in one message: the ack covers the value set before it
    jid2 = project.job(
        "fees", "!turn 1\nfee: SGD 5,000,000\n!ack fee_cap: fine\n!end\n"
    )
    assert project.cli("finish", jid2, "--no-pdf").code == 0


@pytest.mark.req("ENG-4")
def test_a_killed_finish_leaves_orphans_that_the_next_finish_replaces(
    project, monkeypatch, capsys
):
    """A kill after the outputs were moved into place but before the job file
    recorded the render: the next finish detects the orphans, removes them,
    logs it and renders again (the deliberate heal)."""
    from coquill_engine import cli
    from coquill_engine.job import store

    jid = started(project)
    real_save = store.save

    def killed(*a, **k):
        raise KeyboardInterrupt  # the process dies before the save

    monkeypatch.setattr(store, "save", killed)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["finish", jid, "--no-pdf", "--project", str(project.root)])
    monkeypatch.setattr(store, "save", real_save)
    d = project.job_dir(jid)
    assert (d / f"{jid}.docx").is_file()  # orphan on disk
    job = project.load(jid)
    assert job.status.value == "review" and not job.outputs
    capsys.readouterr()
    r = project.json("finish", jid, "--no-pdf")
    assert r.code == 0
    rec = next(c for c in r.data["checks"] if c["name"] == "recovered")
    assert f"{jid}.docx" in rec["detail"] and f"{jid}.txt" in rec["detail"]
    job = project.load(jid)
    assert any(
        e.kind == "status_warning" and e.data.get("orphans_removed") for e in job.events
    )
    import hashlib

    docx = next(o for o in job.outputs if o.kind == "docx")
    assert hashlib.sha256((d / docx.path).read_bytes()).hexdigest() == docx.sha256


# --- narrow round: acks over lists and computed values, rule errors, replays ---

LIST_RULE = """coquill: 3
rules:
  - id: many
    check: "milestones|length < 1"
    message: "More than none needs approval."
    severity: escalate
"""
LIST_PARAS = [
    "Client {{ client_name }}",
    "{%p for m in milestones %}",
    "- {{ m.title }}",
    "{%p endfor %}",
]
COMPUTED_RULE = """coquill: 3
fields:
  principal: {type: money, currency: SGD}
computed:
  total_due: {expr: "principal * 1.05", type: money}
rules:
  - id: small
    check: total_due < 100
    message: "Totals of 100 or more need approval."
    severity: escalate
"""


def gap_reasons(r):
    return [g.split(": ")[1].split(" ")[0] for g in r.lines("gaps")]


@pytest.mark.req("ENG-2")
def test_ack_over_a_list_holds_through_unrelated_changes_and_rerender(project):
    project.simple("plan", LIST_PARAS, LIST_RULE)
    jid = project.job(
        "plan", "!turn 1\nclient_name: Acme\nmilestones[+].title: One\n!end\n"
    )
    assert "ack" in gap_reasons(project.cli("finish", jid, "--no-pdf"))
    project.set(jid, "!turn 2\n!ack many: the partner approved it\n!end\n")
    project.set(jid, "!turn 3\nclient_name: Acme Pte Ltd\n!end\n")  # unrelated
    assert project.cli("finish", jid, "--draft", "--no-pdf").code == 0
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 0, r.out


@pytest.mark.req("ENG-2")
@pytest.mark.parametrize(
    "change",
    ["milestones[+].title: Two", "milestones[1].title: First"],
    ids=["item added", "item value changed"],
)
def test_ack_over_a_list_lapses_when_the_list_changes(project, change):
    project.simple("plan", LIST_PARAS, LIST_RULE)
    jid = project.job(
        "plan", "!turn 1\nclient_name: Acme\nmilestones[+].title: One\n!end\n"
    )
    project.set(jid, "!turn 2\n!ack many: the partner approved it\n!end\n")
    project.set(jid, f"!turn 3\n{change}\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 3 and r.lines("gaps")[0].startswith("many: ack")


@pytest.mark.req("ENG-2", "ENG-10")
def test_ack_over_a_computed_value_holds_then_lapses_when_an_input_changes(project):
    project.simple(
        "loan",
        ["Total {{ total_due }} on {{ principal }} for {{ name }}"],
        COMPUTED_RULE,
    )
    jid = project.job("loan", "!turn 1\nname: A\nprincipal: SGD 2,000,000\n!end\n")
    project.set(jid, "!turn 2\n!ack small: approved\n!end\n")
    project.set(jid, "!turn 3\nname: B\n!end\n")  # unrelated: still covered
    assert project.cli("finish", jid, "--draft", "--no-pdf").code == 0
    project.set(jid, "!turn 4\nprincipal: SGD 3,000,000\n!end\n")
    r = project.cli("finish", jid, "--no-pdf")
    assert r.code == 3 and r.lines("gaps")[0].startswith("small: ack")


@pytest.mark.req("ENG-4", "ENG-19")
def test_retried_finish_with_other_options_says_they_were_not_applied(project):
    jid = started(project)
    assert project.cli("finish", jid, "--no-pdf").code == 0
    plain = project.json("finish", jid, "--no-pdf")
    assert not [c for c in plain.data["checks"] if c["name"] in ("options", "missing")]
    r = project.json("finish", jid, "--no-pdf", "--review-copy", "--draft")
    assert r.code == 0 and r.data["replayed"] is True
    opt = next(c for c in r.data["checks"] if c["name"] == "options")
    assert "already done" in opt["detail"]
    assert "--draft" in opt["detail"] and "--review-copy" in opt["detail"]
    (project.job_dir(jid) / f"{jid}.txt").unlink()
    r = project.json("finish", jid, "--no-pdf")
    assert f"output/{jid}/{jid}.txt" in [o["path"] for o in r.data["outputs"]]
    miss = [c for c in r.data["checks"] if c["name"] == "missing"]
    assert miss and f"{jid}.txt" in miss[0]["detail"]
