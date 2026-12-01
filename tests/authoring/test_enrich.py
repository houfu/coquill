"""WP-J: S5 enrich (decision 17): the overlay draft is linted against the
tagged template and shown as a question table; errors block."""

from __future__ import annotations

import json

import pytest

from test_prove_support import NOW, overlay_text, spike2_workspace

pytest.importorskip("lxml")


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    from test_prove_support import skip_gate1_record

    monkeypatch.setenv("COQUILL_NOW", NOW)
    skip_gate1_record(monkeypatch)


def cli(paths, argv, body, tmp_path):
    import io
    import contextlib

    from coquill_engine import cli as cli_mod

    f = tmp_path / f"body_{len(list(tmp_path.glob('body_*')))}.yaml"
    f.write_text(body, encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli_mod.main(
            argv + ["--project", str(paths.root), "--in", str(f), "--json"]
        )
    return code, json.loads(buf.getvalue())


@pytest.mark.req("ENG-7", "ENG-2")
def test_question_table_one_row_per_question(tmp_path):
    from coquill_engine.authoring.enrich import TABLE_HEAD, enrich

    paths, ws = spike2_workspace(tmp_path)
    text = overlay_text(
        governing_law="{label: Governing law, default: Singapore law}",
    ) + (
        "rules:\n  - {id: dates, check: party_1_signature_date >= effective_date, "
        "message: Signing before the effective date., severity: escalate}\n"
    )
    rep = enrich(ws, text, now=NOW)
    assert rep.status == "done", rep.summary
    assert rep.table[0] == TABLE_HEAD
    rows = {r[0]: r for r in rep.table[1:]}
    assert len(rows) == 15  # every field of the spike 2 template
    assert rows["purpose"][1:4] == [
        "Purpose",
        "What is the purpose?",
        "What the parties are evaluating",
    ]
    assert rows["effective_date"][4] == "date [d MMMM yyyy]"
    assert rows["governing_law"][5] == "Singapore law (proposed by Claude)"
    assert "escalate" in rows["party_1_signature_date"][6]
    assert "escalate" in rows["effective_date"][6]
    assert rep.open_questions == [
        "default for governing_law is proposed by Claude: accept it?"
    ]
    assert ws.record.stages["S5"].status == "done"
    assert (ws.dir / "overlay.draft.yaml").is_file()
    lint = json.loads((ws.dir / "build" / "lint.json").read_text("utf-8"))
    assert lint["pack"] == "nda" and not [
        f for f in lint["findings"] if f["severity"] == "error"
    ]
    # The S4 output is never modified; the working copy is scrubbed.
    assert (ws.dir / "build" / "template.scrubbed.docx").is_file()

    rep = enrich(ws, None, now=NOW, accept_defaults=["governing_law"], by="Pat")
    rows = {r[0]: r for r in rep.table[1:]}
    assert rows["governing_law"][5] == "Singapore law"
    assert rep.open_questions == []


@pytest.mark.req("ENG-7", "ENG-2")
def test_lint_errors_block_s5_through_the_cli(tmp_path):
    paths, ws = spike2_workspace(tmp_path)
    body = (
        "turn: 1\ncoquill: 3\nfields:\n  purpose: {label: Purpose, when: x}\n"
        "  effective_date: {type: boolean}\n!end\n"
    )
    code, out = cli(paths, ["author", "enrich", "author/nda"], body, tmp_path)
    assert code == 9
    assert out["state"] == "error" and out["error"]["code"] == "E_LINT"
    report = out["payload"]
    assert report["status"] == "blocked"
    text = " ".join(report["summary"])
    assert "OVL006" in text  # the overlay restates structure: an error
    assert report["table"][0][0] == "Field"  # the table is shown anyway
    rec = json.loads((ws.dir / "workspace.json").read_text("utf-8"))
    assert rec["stages"]["S5"]["status"] == "blocked"
    # S6 cannot run on a blocked S5.
    code, out = cli(
        paths, ["author", "prove", "author/nda"], "src1: {}\n!end\n", tmp_path
    )
    assert code == 12

    # The same turn replays; a fixed draft as the next turn passes.
    code2, again = cli(paths, ["author", "enrich", "author/nda"], body, tmp_path)
    assert code2 == 9 and again["replayed"] is True
    fixed = "turn: 2\n" + overlay_text() + "!end\n"
    code, out = cli(paths, ["author", "enrich", "author/nda"], fixed, tmp_path)
    assert code == 0, out.get("error")
    assert out["payload"]["status"] == "done"


@pytest.mark.req("ENG-7")
def test_enrich_needs_s4(tmp_path):
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.errors import StateConflict

    paths, ws = spike2_workspace(tmp_path)
    wsmod.mark_stage(ws.record, "S4", "blocked", now=NOW)
    with pytest.raises(StateConflict):
        enrich(ws, overlay_text(), now=NOW)


@pytest.mark.req("ENG-7")
def test_wrapper_body_keys_are_checked():
    from coquill_engine.authoring.enrich import split_body
    from coquill_engine.errors import GrammarError

    assert split_body({"overlay": {"coquill": "3"}, "accept_defaults": "a"}) == (
        {"coquill": "3"},
        ["a"],
        None,
        {},
    )
    assert split_body({"coquill": "3"}) == ({"coquill": "3"}, [], None, {})
    with pytest.raises(GrammarError):
        split_body({"overlay": {}, "wording_origins": {"fields.x.format": "model"}})
    with pytest.raises(GrammarError):
        split_body({"overlay": {}, "accept_all": True})
