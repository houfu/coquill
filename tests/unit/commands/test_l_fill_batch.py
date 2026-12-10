"""``fill`` (GEN-8) and ``batch`` (GEN-11): unattended, deterministic,
never a blank."""

from __future__ import annotations

import json

import pytest

from l_helpers import SPIKE1, Project, merlion


def write_answers(project, data, name="answers.json"):
    path = project.root / name
    if name.endswith(".json"):
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(data, encoding="utf-8")
    return path


@pytest.mark.req("GEN-8")
def test_fill_renders_a_complete_answers_file_deterministically(tmp_path):
    texts, docx = [], []
    for name in ("a", "b"):
        project = Project(tmp_path / name)
        project.consulting()
        r = project.json(
            "fill",
            "consulting_agreement",
            "--answers",
            str(SPIKE1 / "answers_merlion_robotics.json"),
            "--no-pdf",
        )
        assert r.code == 0, r.out
        assert r.data["state"] == "done" and r.data["gaps"] == []
        jid = r.data["job"]
        assert jid == "consulting_agreement_2026-12-01_01"
        d = project.job_dir(jid)
        texts.append((d / f"{jid}.txt").read_text(encoding="utf-8"))
        docx.append((d / f"{jid}.docx").read_bytes())
        job = project.load(jid)
        assert job.unattended is True and job.status.value == "done"
        assert all(
            e.source.kind.value == "answers"
            and e.source.ref == "answers_merlion_robotics.json"
            for e in job.scalars.values()
            if e.source.kind.value != "default"
        )
    assert texts[0] == texts[1] and docx[0] == docx[1]
    assert "SGD 48,000.00" in texts[0]


@pytest.mark.req("GEN-8", "ENG-4", "D5")
def test_fill_with_missing_answers_lists_them_and_renders_nothing(project):
    project.consulting()
    path = write_answers(project, merlion(client_email=None, bank_name=None))
    r = project.cli("fill", "consulting_agreement", "--answers", str(path))
    assert r.code == 3
    assert r.lines("gaps") == [
        "client_email: missing (Client email)",
        "bank_name: missing (Bank name)",
    ]
    jid = "consulting_agreement_2026-12-01_01"
    files = sorted(p.name for p in project.job_dir(jid).iterdir())
    assert files == [f"{jid}.job.json"]  # answers kept, no document
    assert (
        project.load(jid).scalars["client_name"].value == "Merlion Robotics Pte. Ltd."
    )


@pytest.mark.req("GEN-8", "D6")
def test_fill_yaml_answers_are_strings_first(project):
    project.simple(
        "letter",
        [
            "Country: {{ country }} Code: {{ code }}",
            "{% if include_note %}Note: yes{% endif %}",
        ],
    )
    path = write_answers(
        project, "country: No\ncode: 012\ninclude_note: yes\n", name="answers.yaml"
    )
    r = project.json("fill", "letter", "--answers", str(path), "--no-pdf")
    assert r.code == 0, r.out
    txt = (project.root / r.data["outputs"][1]["path"]).read_text()
    assert "Country: No Code: 012" in txt and "Note: yes" in txt


@pytest.mark.req("GEN-8", "D6")
def test_fill_json_scalars_only_for_matching_types(project):
    project.consulting()
    data = merlion(client_name=True, compensation_amount=48000)
    r = project.json(
        "fill", "consulting_agreement", "--answers", str(write_answers(project, data))
    )
    assert r.code == 3
    assert [(g["field"], g["reason"]) for g in r.data["gaps"]] == [
        ("client_name", "missing")
    ]
    assert "true/false" in r.data["gaps"][0]["detail"]
    assert [ln["path"] for ln in r.data["lines"] if ln["status"] == "rejected"] == [
        "client_name"
    ]
    job = project.load(r.data["job"])
    assert job.scalars["compensation_amount"].value == {
        "amount": "48000.00",
        "currency": "SGD",
    }


@pytest.mark.req("GEN-8")
def test_fill_never_drops_an_unknown_answer_silently(project):
    project.consulting()
    data = merlion(client_nmae="typo")
    r = project.cli(
        "fill", "consulting_agreement", "--answers", str(write_answers(project, data))
    )
    assert r.code == 3
    assert r.lines("gaps")[0].startswith(
        "client_nmae: missing (answer rejected: unknown field"
    )
    assert any("client_name" in ln for ln in r.lines("rejected"))


@pytest.mark.req("GEN-8", "GEN-4")
def test_fill_cannot_confirm_an_assumed_currency(project):
    project.consulting(overlay="coquill: 3\n")
    path = write_answers(project, merlion())
    r = project.cli("fill", "consulting_agreement", "--answers", str(path))
    assert r.code == 3
    assert r.lines("gaps")[0].startswith("compensation_amount: confirm")


@pytest.mark.req("GEN-8", "GEN-10")
def test_unattended_runs_record_no_human_review_and_cannot_sign_off(project):
    project.consulting(
        "coquill: 3\nreview: required\nfields:\n"
        "  compensation_amount: {type: money, currency: SGD}\n"
    )
    path = write_answers(project, merlion())
    r = project.json("fill", "consulting_agreement", "--answers", str(path), "--no-pdf")
    assert r.code == 0
    assert any(
        c["name"] == "signoff" and "no human review" in c["detail"]
        for c in r.data["checks"]
    )
    jid = r.data["job"]
    rec = json.loads((project.job_dir(jid) / "record.json").read_text())
    assert rec["job"]["unattended"] is True and rec["signoff"] is None
    assert rec["job"]["human_review"] == "no human review"
    md = (project.job_dir(jid) / "record.md").read_text()
    assert "Unattended (fill/batch): no human review" in md
    assert "Not signed off" in md
    s = project.cli("signoff", jid, stdin="by: A. Reviewer\n!end\n")
    assert s.code == 12
    assert "no human review" in s.out


# --- batch --------------------------------------------------------------------

CSV_FIELDS = [
    "client_name",
    "client_email",
    "fee_amount",
    "milestones[1].title",
    "milestones[2].title",
]


@pytest.mark.req("GEN-11")
def test_batch_renders_complete_rows_and_lists_incomplete_ones(project):
    project.simple(
        "invoice",
        [
            "Client {{ client_name }} <{{ client_email }}> fee {{ fee_amount }}",
            "{%p for m in milestones %}",
            "- {{ m.title }}",
            "{%p endfor %}",
        ],
        "coquill: 3\nfields:\n  fee_amount: {type: money, currency: SGD}\n",
    )
    rows = project.root / "rows.csv"
    rows.write_text(
        ",".join(CSV_FIELDS)
        + "\n"
        + 'Smith & Sons <UK> Ltd,a@x.example,"1,000",Survey,Report\n'
        + "Beta Pte Ltd,,500,Only,\n"
        + "\n"
        + "Gamma LLP,g@x.example,250,One,Two\n",
        encoding="utf-8",
    )
    r = project.json("batch", "invoice", "--rows", str(rows), "--no-pdf")
    assert r.code == 3
    summary = r.data["payload"]
    assert summary == {
        "rows": 3,
        "rendered": 2,
        "incomplete": 1,
        "failed": 0,
        "jobs": [
            "invoice_2026-12-01_01",
            "invoice_2026-12-01_02",
            "invoice_2026-12-01_03",
        ],
    }
    assert [(g["field"], g["reason"]) for g in r.data["gaps"]] == [
        ("row 3 client_email", "missing")
    ]
    t1 = (
        project.job_dir("invoice_2026-12-01_01") / "invoice_2026-12-01_01.txt"
    ).read_text()
    assert "Client Smith & Sons <UK> Ltd <a@x.example> fee SGD 1,000.00" in t1
    assert "- Survey" in t1 and "- Report" in t1
    second = project.job_dir("invoice_2026-12-01_02")
    assert sorted(p.name for p in second.iterdir()) == [
        "invoice_2026-12-01_02.job.json"
    ]
    job = project.load("invoice_2026-12-01_03")
    assert job.scalars["client_name"].source.ref == "rows.csv:5"
    text = project.cli("batch", "invoice", "--rows", str(rows), "--no-pdf")
    assert any(ln.startswith("batch:") for ln in text.out.splitlines())


@pytest.mark.req("GEN-11")
def test_batch_map_renames_columns(project):
    project.simple("note", ["Dear {{ client_name }}"])
    rows = project.root / "rows.csv"
    rows.write_text("Client\nAcme\n", encoding="utf-8")
    mapping = project.root / "map.yaml"
    mapping.write_text("Client: client_name\n", encoding="utf-8")
    r = project.json(
        "batch", "note", "--rows", str(rows), "--map", str(mapping), "--no-pdf"
    )
    assert r.code == 0, r.out
    assert r.data["payload"]["rendered"] == 1


@pytest.mark.req("GEN-5", "GEN-8", "GEN-11")
def test_unattended_runs_warn_pck007_on_a_non_ready_pack_and_record_it(project):
    project.consulting()  # no meta.status: effective status draft
    full = write_answers(project, merlion())
    r = project.json("fill", "consulting_agreement", "--answers", str(full), "--no-pdf")
    assert r.code == 0
    pck = [f for f in r.data["findings"] if f["code"] == "PCK007"]
    assert len(pck) == 1 and pck[0]["severity"] == "warning"
    assert "consulting_agreement is draft, not ready" in pck[0]["message"]
    assert not any(c["name"] == "template_status" for c in r.data["checks"])
    jid = r.data["job"]
    assert [w.code for w in project.load(jid).warnings].count("PCK007") == 1
    rec = json.loads((project.job_dir(jid) / "record.json").read_text())
    assert "PCK007" in [w["code"] for w in rec["warnings"]]
    assert "PCK007" in (project.job_dir(jid) / "record.md").read_text()
    gappy = write_answers(project, merlion(client_email=None), name="gappy.json")
    r = project.json("fill", "consulting_agreement", "--answers", str(gappy))
    assert r.code == 3 and [f["code"] for f in r.data["findings"]] == ["PCK007"]
    rows = project.root / "rows.csv"
    rows.write_text("client_name\nAcme\nBeta\n", encoding="utf-8")
    r = project.json("batch", "consulting_agreement", "--rows", str(rows), "--no-pdf")
    assert [f["code"] for f in r.data["findings"]] == ["PCK007"]
