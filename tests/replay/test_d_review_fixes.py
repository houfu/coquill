"""Code-review fixes in ``fill``, ``batch`` and ``finish`` (DESIGN.md §21):
RV1 (unused is decided from reachability), RV2 (batch rows warn and carry
their lines and checks), RV8 (cell counts, duplicate header), RV6 (orphan
removal by exact name only), RV11 (a replay with a missing output fails),
OUT010 (metadata left after the scrub is a failed render). Each property
has its accept side."""

from __future__ import annotations

import argparse
import json
import re

import pytest

NESTED = [
    "Agreement for {{ client }}.",
    "{%p if include_a %}",
    "Part A applies. Note: {{ a_note }}",
    "{%p endif %}",
    "End.",
]
NESTED_OV = (
    "coquill: 3\nmeta: {status: draft}\n"
    'fields:\n  include_a: {type: boolean, default: "no"}\n'
    "  a_note: {required: false}\n  fee: {type: money, currency: SGD}\n"
)


def pack(d_kit, root, paras=NESTED, overlay=NESTED_OV, name="p"):
    d = root / "templates" / name
    d_kit.docx(d / "t.docx", paras)
    if overlay is not None:
        (d / "coquill.yaml").write_text(overlay, encoding="utf-8")


def project(tmp_path, d_kit, paras=NESTED, overlay=NESTED_OV):
    root = tmp_path / "proj"
    (root / "output").mkdir(parents=True)
    pack(d_kit, root, paras, overlay)
    return root


def fill(eng, root, text, *extra, expect=0):
    f = root / "answers.yaml"
    f.write_text(text, encoding="utf-8")
    return eng("fill", "p", "--answers", str(f), "--no-pdf", *extra, expect=expect)


def batch(eng, root, csv, expect=0):
    (root / "rows.csv").write_text(csv, encoding="utf-8")
    return eng(
        "batch", "p", "--rows", str(root / "rows.csv"), "--no-pdf", expect=expect
    )


def docs(root):
    return sorted((root / "output").rglob("*.docx"))


# --------------------------------------------------------------------- RV1


@pytest.mark.req("GEN-8", "ENG-5")
def test_fill_unused_answer_is_reported_and_a_rejected_reachable_one_is_a_gap(
    tmp_path, d_kit
):
    root = project(tmp_path, d_kit)
    eng = d_kit.Engine(root)
    ok = fill(eng, root, "client: Acme\ninclude_a: no\na_note: Hidden note\n")
    assert "a_note: not used in this document" in ok.line("rejected")
    assert ok.line("gaps") is None and docs(root)
    # a reachable field whose answer was not applied is a gap: no document
    root2 = tmp_path / "two"
    (root2 / "output").mkdir(parents=True)
    pack(d_kit, root2)
    eng2 = d_kit.Engine(root2)
    bad = fill(
        eng2,
        root2,
        "client: Acme\ninclude_a: yes\na_note: x\nnot_a_field: 1\n",
        expect=3,
    )
    assert bad.lines("gaps")[0].startswith("not_a_field: missing (answer rejected")
    assert not docs(root2)


@pytest.mark.req("GEN-8", "ENG-5")
def test_a_rejection_worded_as_unused_for_a_reachable_field_is_still_a_gap(
    tmp_path, d_kit
):
    """The property on its own (whatever apply says): unused comes from the
    job's final reachability, never from the wording of a rejection."""
    from coquill_engine.commands.fill import UNUSED, line_gaps
    from coquill_engine.schema.job import (
        JobFile,
        SourceKind,
        ValueEntry,
        ValueSource,
    )
    from coquill_engine.schema.response import LineResult
    from coquill_engine.template.compiler import compile_pack
    from coquill_engine.template.pack import load_pack

    root = project(tmp_path, d_kit)
    compiled = compile_pack(load_pack("p", [root / "templates"]))
    job = JobFile(job_id="p_2026-12-01_01", job_uid="0" * 32)
    yes = ValueEntry(True, "yes", ValueSource(SourceKind.ANSWERS))
    job.scalars["include_a"] = yes
    wrong = LineResult(3, "a_note", "rejected", reason=f"{UNUSED} (sic)")
    assert [g.field for g in line_gaps([wrong], job, compiled)] == ["a_note"]
    job.scalars["include_a"] = ValueEntry(False, "no", ValueSource(SourceKind.ANSWERS))
    hidden = LineResult(3, "a_note", "rejected", reason="hidden until include_a")
    assert line_gaps([hidden], job, compiled) == []
    assert hidden.reason.startswith(UNUSED)


# ------------------------------------------------------------- RV2, RV8


@pytest.mark.req("GEN-11", "ENG-5")
def test_batch_rows_warn_with_their_lines_and_clean_rows_are_ok(tmp_path, d_kit):
    root = project(tmp_path, d_kit)
    eng = d_kit.Engine(root)
    r = batch(
        eng,
        root,
        "client,include_a,a_note\nAcme,no,Hidden note\nBeta,yes,Shown\n\n",
    )
    assert r.line("batch") == "2 rows, 2 rendered, 0 incomplete, 0 failed"  # blank line
    checks = r.lines("checks")
    assert any(re.match(r"row 2 warn: \S+: 1 line\(s\) not applied", c) for c in checks)
    assert any(re.match(r"row 3 ok: ", c) for c in checks)
    assert "line 3 row 2 a_note: not used in this document" in r.line("rejected")


@pytest.mark.req("GEN-11", "ENG-5")
def test_batch_cell_count_and_duplicate_header(tmp_path, d_kit):
    root = project(tmp_path, d_kit, ["Client: {{ client }} at {{ address }}"], None)
    eng = d_kit.Engine(root)
    bad = batch(eng, root, "client,address\nAcme, Inc.,1 Marina Road\n", expect=3)
    assert bad.line("checks") == (
        "row 2 fail: 3 cells, but the header has 2 (an unquoted comma?); "
        "nothing was filled"
    )
    assert not docs(root)
    dup = batch(eng, root, "client,address,client\nA,B,C\n", expect=5)
    assert "names client twice" in dup.line("error")
    assert not docs(root)
    good = batch(eng, root, 'client,address\n"Acme, Inc.",1 Marina Road\n')
    assert good.line("batch") == "1 rows, 1 rendered, 0 incomplete, 0 failed"
    from coquill_engine.word.text import docx_to_text

    assert "Client: Acme, Inc. at 1 Marina Road" in docx_to_text(docs(root)[0])


# ------------------------------------------------------------- RV6, RV11


def _finished(eng, root):
    job = eng("start", "p", body="!from user\nclient: Acme\n!end\n").job
    done = eng("finish", job, "--no-pdf")
    assert done.state == "done"
    return job, root / "output" / job


@pytest.mark.req("GEN-4", "ENG-5")
def test_finish_removes_only_exact_orphan_names(tmp_path, d_kit):
    root = project(tmp_path, d_kit, ["Client: {{ client }}", "Note: {{ note }}"], None)
    eng = d_kit.Engine(root)
    job = eng("start", "p", body="!from user\nclient: Acme\n!end\n").job
    jd = root / "output" / job
    mine = jd / f"{job}_DRAFT - client comments.docx"
    signed = jd / f"{job} signed.pdf"
    stale = jd / f"{job}.txt"
    partial = jd / f".{job}.partial"
    mine.write_bytes(b"user copy")
    signed.write_bytes(b"%PDF-1.4 user scan")
    stale.write_text("stale text from an interrupted render", encoding="utf-8")
    partial.mkdir()
    eng("set", job, body="!turn 2\nnote: hello\n!end\n")
    r = eng("finish", job, "--no-pdf")
    assert r.state == "done"
    assert mine.read_bytes() == b"user copy" and signed.exists()
    assert not partial.exists()
    assert "stale text" not in stale.read_text("utf-8")
    rec = r.line("checks") and [
        c for c in r.lines("checks") if c.startswith("recovered")
    ]
    assert rec and f"{job}.txt" in rec[0] and "interrupted render" in rec[0]
    assert mine.name not in rec[0] and signed.name not in rec[0]


@pytest.mark.req("GEN-4", "ENG-5")
def test_finish_replay_with_a_missing_output_fails_and_the_normal_replay_is_ok(
    tmp_path, d_kit
):
    root = project(tmp_path, d_kit, ["Client: {{ client }}"], None)
    eng = d_kit.Engine(root)
    job, jd = _finished(eng, root)
    again = eng("finish", job, "--no-pdf")
    assert again.line("replayed") and again.code == 0
    (jd / f"{job}.docx").unlink()
    gone = eng("finish", job, "--no-pdf", expect=12)
    assert f"missing fail: output/{job}/{job}.docx has been deleted" in "\n".join(
        gone.lines("checks")
    )
    assert gone.line("hint") == f"reopen {job}, then finish it again"


# -------------------------------------------------------------- OUT010


def _leaky(monkeypatch):
    """The real renderer, plus an OUT010 finding as a failing scrub gives."""
    from coquill_engine.lint.registry import make
    from coquill_engine.render import renderer

    real = renderer.render_job

    def leaky(*a, **k):
        out = real(*a, **k)
        out.findings.append(make("OUT010", item="core:creator", value="A. Author"))
        return out

    monkeypatch.setattr(renderer, "render_job", leaky)


def _ctx(root):
    import datetime as dt

    from coquill_engine.context import RunContext
    from coquill_engine.paths import discover

    return RunContext(
        paths=discover(str(root)),
        now=dt.datetime(2026, 12, 1, 1, 30, tzinfo=dt.timezone.utc),
        stdin=None,
        json=False,
        argv=[],
    )


@pytest.mark.req("ENG-18", "ENG-4")
def test_out010_is_a_failed_render_with_no_output(tmp_path, d_kit, monkeypatch):
    from coquill_engine.commands import batch as batch_cmd
    from coquill_engine.commands import finish as finish_cmd
    from coquill_engine.errors import OutputCheckFailed

    monkeypatch.setenv("COQUILL_NOW", d_kit.NOW)
    root = project(tmp_path, d_kit, ["Client: {{ client }}"], None)
    eng = d_kit.Engine(root)
    job = eng("start", "p", body="!from user\nclient: Acme\n!end\n").job
    _leaky(monkeypatch)
    args = argparse.Namespace(
        job=job, draft=False, no_pdf=True, review_copy=False, json=False, project=None
    )
    with pytest.raises(OutputCheckFailed) as exc:
        finish_cmd.run(args, _ctx(root))
    assert exc.value.exit_code == 11
    assert not docs(root)
    stored = json.loads((root / "output" / job / f"{job}.job.json").read_text())
    assert stored["status"] != "done"
    assert stored["events"][-1]["kind"] == "render_failed"

    (root / "rows.csv").write_text("client\nAcme\n", encoding="utf-8")
    bargs = argparse.Namespace(
        template="p",
        rows=str(root / "rows.csv"),
        map=None,
        draft=False,
        no_pdf=True,
        json=False,
        project=None,
    )
    resp = batch_cmd.run(bargs, _ctx(root))
    assert resp.payload.failed == 1 and resp.payload.rendered == 0
    assert resp.exit_code == 3
    assert any(
        c.status == "fail" and "E_OUTPUT_CHECK" in (c.detail or "") for c in resp.checks
    )
    assert not docs(root)


# ------------------------------------------------------------- RV5 markers


@pytest.mark.req("GEN-5", "ENG-2")
def test_a_draft_with_pending_markers_says_so_and_a_final_render_does_not(
    tmp_path, d_kit
):
    root = project(tmp_path, d_kit, ["Client: {{ client }}", "Bank: {{ bank }}"], None)
    eng = d_kit.Engine(root)
    job = eng(
        "start", "p", body="!from user\nclient: Acme\n!pending bank: to follow\n!end\n"
    ).job
    refused = eng("finish", job, "--no-pdf", expect=3)  # final: a gap, no output
    assert not docs(root) and refused.lines("gaps")
    draft = eng("finish", job, "--draft", "--no-pdf")
    assert "pending warn: printed as [PENDING: …]: bank" in draft.lines("checks")
    assert any(w.startswith("OUT015") and "bank" in w for w in draft.lines("warning"))
    stored = json.loads((root / "output" / job / f"{job}.job.json").read_text())
    renders = [e for e in stored["events"] if e["kind"] == "render"]
    assert renders and all(e["data"]["pending_markers"] is True for e in renders)
    assert any(w["code"] == "OUT015" for w in stored["warnings"])

    eng("set", job, body="!turn 2\nbank: DBS 123\n!end\n")
    final = eng("finish", job, "--no-pdf")
    assert final.state == "done"
    assert not [c for c in final.lines("checks") if c.startswith("pending")]
    assert not [w for w in final.lines("warning") if w.startswith("OUT015")]
    stored = json.loads((root / "output" / job / f"{job}.job.json").read_text())
    last = [e for e in stored["events"] if e["kind"] == "render"][-1]
    assert last["data"]["pending_markers"] is False
