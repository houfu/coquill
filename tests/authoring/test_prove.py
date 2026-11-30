"""WP-J: S6 prove (AUT-7): round trip against each source, deviations labelled
KNOWN / NOISE / UNEXPECTED, unseen branch combinations rendered."""

from __future__ import annotations

import json

import pytest

from test_prove_support import (
    NOW,
    SPIKE2_TEMPLATE,
    p1_answers,
    project,
    replace_in_part,
    run_stages,
    sha,
    spike2_workspace,
)

pytest.importorskip("lxml")


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", NOW)


def labels(report):
    return [d.label for r in report.results for d in r.deviations]


@pytest.mark.req("AUT-7")
def test_spike2_template_reproduces_p1_with_zero_unexpected(tmp_path):
    paths, ws = spike2_workspace(tmp_path)
    report, stage = run_stages(ws)
    assert stage.status == "done"
    assert "UNEXPECTED" not in labels(report)
    (result,) = report.results
    assert result.source_id == "src1"
    # The only differences are the metadata the scrub removed (P1 carries
    # planted creator/company metadata): labelled NOISE, never ignored.
    assert result.deviations and all(
        d.label == "NOISE" and d.kind == "part" for d in result.deviations
    )
    assert any(d.location.part == "docProps/core.xml" for d in result.deviations)
    assert ws.record.stages["S6"].status == "done"
    saved = json.loads((ws.dir / "prove" / "roundtrip.json").read_text("utf-8"))
    assert saved["template_sha256"] == report.template_sha256
    assert (ws.dir / "prove" / "answers" / "src1.yaml").is_file()
    # AUT-9: the source copy is untouched.
    assert sha(ws.dir / "sources" / "src1.docx") == ws.record.sources[0].sha256


@pytest.mark.req("AUT-7")
def test_planted_word_in_the_template_is_unexpected(tmp_path):
    """A word added outside every plan row (spike 2 control nc1's defect,
    planted after tagging) is UNEXPECTED and blocks S6."""
    paths, ws = spike2_workspace(tmp_path)
    replace_in_part(
        ws.dir / "build" / "template.docx",
        "word/document.xml",
        "irreparable harm",
        "serious irreparable harm",
    )
    report, stage = run_stages(ws)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert len(bad) == 1
    assert bad[0].kind == "text" and "serious irreparable" in bad[0].after
    assert bad[0].location.path.startswith("src1/body/")
    assert stage.status == "blocked"
    assert ws.record.stages["S6"].status == "blocked"


@pytest.mark.req("AUT-7")
def test_answer_that_does_not_reproduce_the_precedent_is_unexpected(tmp_path):
    paths, ws = spike2_workspace(tmp_path)
    answers = p1_answers()
    answers["party_1_name"] = "Helios Grid Pte Ltd"  # the precedent has dots
    report, stage = run_stages(ws, answers=answers)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert [d.kind for d in bad] == ["text"]
    assert "differs from plan rows" in bad[0].reason
    assert stage.status == "blocked"


@pytest.mark.req("AUT-7")
def test_formatting_change_is_unexpected(tmp_path):
    paths, ws = spike2_workspace(tmp_path)
    # Bold the run holding a static clause: same text, other formatting.
    import zipfile

    docx = ws.dir / "build" / "template.docx"
    xml = zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")
    t = xml.index("irreparable harm")
    run = max(xml.rfind("<w:r>", 0, t), xml.rfind("<w:r ", 0, t))
    old = xml[run:t]
    if "<w:rPr>" in old:
        new = old.replace("<w:rPr>", "<w:rPr><w:b/>", 1)
    else:
        head = old[: old.index(">") + 1]
        new = old.replace(head, head + "<w:rPr><w:b/></w:rPr>", 1)
    replace_in_part(docx, "word/document.xml", old, new)
    report, stage = run_stages(ws)
    kinds = [
        d.kind for r in report.results for d in r.deviations if d.label == "UNEXPECTED"
    ]
    assert kinds == ["formatting"]
    assert stage.status == "blocked"


@pytest.mark.req("AUT-7")
def test_style_part_change_is_unexpected(tmp_path):
    """Spike 2 control nc8: a styles.xml change is a part deviation."""
    paths, ws = spike2_workspace(tmp_path)
    import zipfile

    docx = ws.dir / "build" / "template.docx"
    styles = zipfile.ZipFile(docx).read("word/styles.xml").decode("utf-8")
    assert "<w:docDefaults>" in styles
    replace_in_part(
        docx, "word/styles.xml", "<w:docDefaults>", "<w:docDefaults><!-- x -->"
    )
    report, stage = run_stages(ws)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert [(d.kind, d.location.part) for d in bad] == [("part", "word/styles.xml")]


@pytest.mark.req("AUT-7")
def test_every_source_needs_answers_and_unknown_sources_are_refused(tmp_path):
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove
    from coquill_engine.errors import GrammarError

    from test_prove_support import overlay_text

    paths, ws = spike2_workspace(tmp_path)
    enrich(ws, overlay_text(), now=NOW)
    with pytest.raises(GrammarError):
        prove(ws, {"src9": p1_answers()}, now=NOW)
    with pytest.raises(GrammarError):
        prove(ws, {}, now=NOW)


@pytest.mark.req("AUT-7")
def test_answer_gaps_stop_the_proof(tmp_path):
    from coquill_engine.errors import IncompleteError

    paths, ws = spike2_workspace(tmp_path)
    answers = p1_answers()
    del answers["purpose"]
    with pytest.raises(IncompleteError) as exc:
        run_stages(ws, answers=answers)
    assert "purpose" in str(exc.value)


@pytest.mark.req("AUT-7")
def test_labeller_rules():
    from coquill_engine.authoring.prove import _Labeller
    from coquill_engine.schema.authoring import PlanEntry, TagPlan

    def entry(pid, op, literal, tag, span=(0, 3)):
        return PlanEntry("R1", op, pid, list(span), literal, tag, literal)

    plan = TagPlan(
        "src1",
        "x",
        [
            entry("src1/body/0001", "wrap_variable", "[•]", "{{ date_signed }}"),
            entry("src1/body/0002", "remove_scaffolding", "[x]", ""),
            entry("src1/body/0003", "wrap_variable", "Acme", "{{ name }}", (0, 4)),
        ],
    )
    lab = _Labeller("src1", plan, None, {"date_signed": "1 May 2030", "name": "Acme"})
    # edge whitespace only
    assert lab.label("src1/body/0009", "Clause ", "Clause")[0] == "NOISE"
    # scaffolding replaced by the answer as printed
    assert lab.label("src1/body/0001", "[•] x", "1 May 2030 x") == ("KNOWN", "R1")
    assert lab.label("src1/body/0001", "[•] x", "2 May 2030 x")[0] == "UNEXPECTED"
    # a text-changing op explains the paragraph
    assert lab.label("src1/body/0002", "[x] y", " y")[0] == "KNOWN"
    # a precedent's literal must be reproduced exactly
    assert lab.label("src1/body/0003", "Acme Ltd", "Acme Pte")[0] == "UNEXPECTED"
    # no plan row: unexpected
    assert lab.label("src1/body/0007", "a", "b")[0] == "UNEXPECTED"
    # another source is not under the plan
    other = _Labeller("src2", plan, None, {})
    assert other.label("src2/body/0002", "a", "b")[0] == "UNEXPECTED"


@pytest.mark.req("AUT-7")
def test_combination_assignments():
    from itertools import combinations

    from coquill_engine.authoring.prove import assignments

    small = {"a": ["yes", "no"], "b": ["x", "y", "z"]}
    assert len(assignments(small)) == 6
    gates = {f"g{i}": ["yes", "no"] for i in range(6)}  # 64 > 16: pairwise
    rows = assignments(gates)
    assert len(rows) < 64
    for a, b in combinations(gates, 2):
        for va in gates[a]:
            for vb in gates[b]:
                assert any(r[a] == va and r[b] == vb for r in rows), (a, va, b, vb)


@pytest.mark.req("AUT-7", "AUT-2")
def test_adopted_workspace_has_no_round_trip(tmp_path):
    """entry S5 (adopt): no source under a plan; combinations still render."""
    import shutil

    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove

    paths = project(tmp_path)
    ws = wsmod.create(paths, "adopted", entry="S5", now=NOW)
    (ws.dir / "build").mkdir(parents=True)
    shutil.copy2(SPIKE2_TEMPLATE, ws.dir / "build" / "template.docx")
    wsmod.save(paths, ws)
    from test_prove_support import overlay_text

    assert enrich(ws, overlay_text(), now=NOW).status == "done"
    report, stage = prove(ws, {"case1": p1_answers()}, now=NOW)
    assert report.results[0].deviations == []
    assert "round trip: not applicable (adopted)" in stage.summary
    assert stage.status == "done"


INSURANCE = (
    "The Supplier shall maintain professional indemnity insurance of not less "
    "than SGD 1,000,000 throughout the term."
)


def insurance_plan(true_text: str):
    from test_prove_support import form_entry

    return [
        form_entry("R02", "wrap_variable", 1, "[•]", "{{ agreement_date }}"),
        form_entry(
            "R14",
            "wrap_variable",
            7,
            f"[{INSURANCE}]",
            "{% if has_pi_insurance %}"
            + true_text
            + "{% else %}No insurance obligation applies.{% endif %}",
        ),
    ]


FORM_OVERLAY = (
    "coquill: 3\nfields:\n  agreement_date: {label: Agreement date}\n"
    "  has_pi_insurance: {label: Insurance clause}\n"
)


@pytest.mark.req("AUT-7")
@pytest.mark.parametrize("answer", ["yes", "no"])
def test_surviving_scaffolding_blocks_s6(tmp_path, answer):
    """Package H's bug, hand-built: the option's true branch keeps the form's
    brackets. The blank form has them too, so the text round trip agrees;
    the scaffolding check reads every proving render (the answer set and the
    unseen combination) and blocks S6 either way the clause is answered."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove

    from test_prove_support import form_workspace

    paths, ws = form_workspace(tmp_path, insurance_plan(f"[{INSURANCE}]"))
    assert enrich(ws, FORM_OVERLAY, now=NOW).status == "done"
    answers = {"agreement_date": "1 March 2027", "has_pi_insurance": answer}
    report, stage = prove(ws, {"src1": answers}, now=NOW)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert stage.status == "blocked"
    assert bad and all(d.location.path == "src1/body/0007" for d in bad)
    where = "src1" if answer == "yes" else "combo_01"
    assert any(d.reason == f"scaffolding of R14 survives in {where}" for d in bad), [
        d.reason for d in bad
    ]
    assert ws.record.stages["S6"].status == "blocked"


@pytest.mark.req("AUT-7")
def test_scaffolding_removed_by_the_plan_passes(tmp_path):
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove

    from test_prove_support import form_workspace

    paths, ws = form_workspace(tmp_path, insurance_plan(INSURANCE))
    assert enrich(ws, FORM_OVERLAY, now=NOW).status == "done"
    answers = {"agreement_date": "1 March 2027", "has_pi_insurance": "no"}
    report, stage = prove(ws, {"src1": answers}, now=NOW)
    assert stage.status == "done", stage.summary
    assert "UNEXPECTED" not in labels(report)
    assert [c.assignment for c in report.combos] == [{"has_pi_insurance": "yes"}]


@pytest.mark.req("AUT-7")
@pytest.mark.parametrize(
    "true_text",
    [
        "[The Supplier keeps insurance.]",  # reworded, still bracketed
        INSURANCE + " [{{ agreement_date }}]",  # a bracket around a value
    ],
)
def test_bracket_count_catches_reworded_scaffolding(tmp_path, true_text):
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove

    from test_prove_support import form_workspace

    paths, ws = form_workspace(tmp_path, insurance_plan(true_text))
    assert enrich(ws, FORM_OVERLAY, now=NOW).status == "done"
    answers = {"agreement_date": "1 March 2027", "has_pi_insurance": "yes"}
    report, stage = prove(ws, {"src1": answers}, now=NOW)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert stage.status == "blocked"
    assert any("scaffolding of R14 survives in src1" in d.reason for d in bad)
