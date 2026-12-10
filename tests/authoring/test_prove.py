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
    from test_prove_support import skip_gate1_record

    monkeypatch.setenv("COQUILL_NOW", NOW)
    skip_gate1_record(monkeypatch)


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


@pytest.mark.req("AUT-7", "AUT-6")
@pytest.mark.parametrize("stage", ["S5", "S6", "S7"])
def test_template_edited_after_the_invariant_check_is_refused(tmp_path, stage):
    """The verifier's case: build/template.docx edited after `author tag`
    passed. Enrich, prove and freeze each refuse it (InvariantFailed)."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.freeze import freeze
    from coquill_engine.authoring.prove import prove
    from coquill_engine.errors import InvariantFailed

    from test_prove_support import overlay_text

    paths, ws = spike2_workspace(tmp_path)
    if stage != "S5":
        enrich(ws, overlay_text(), now=NOW)
    if stage == "S7":
        prove(ws, {"src1": p1_answers()}, now=NOW)
    replace_in_part(
        ws.dir / "build" / "template.docx",
        "word/document.xml",
        "irreparable harm",
        "irreparable harm, and {{ purpose }} may charge interest at 24% per annum",
    )
    with pytest.raises(InvariantFailed) as exc:
        if stage == "S5":
            enrich(ws, overlay_text(), now=NOW)
        elif stage == "S6":
            prove(ws, {"src1": p1_answers()}, now=NOW)
        else:
            freeze(ws, by="Pat Example", version="1.0.0", now=NOW)
    assert "changed after the invariant check" in exc.value.message
    assert not (paths.templates / "nda").exists()


@pytest.mark.req("AUT-7", "AUT-6")
def test_freeze_reruns_the_invariant_check(tmp_path):
    """Even when invariant.json is rewritten to bless an edited template,
    freeze's own invariant check refuses it."""
    from coquill_engine.authoring import invariant
    from coquill_engine.authoring.freeze import freeze
    from coquill_engine.errors import FreezeBlocked
    from coquill_engine.schema._base import dumps, loads
    from coquill_engine.schema.authoring import InvariantReport

    paths, ws = spike2_workspace(tmp_path)
    tpl = ws.dir / "build" / "template.docx"
    replace_in_part(tpl, "word/document.xml", "irreparable harm", "irreparable harms")
    path = ws.dir / "build" / "invariant.json"
    forged = loads(InvariantReport, path.read_text("utf-8"))
    forged.template_sha256 = sha(tpl)
    path.write_text(dumps(forged), encoding="utf-8")
    answers = p1_answers()
    _r, stage = run_stages(ws, answers=answers)
    with pytest.raises(FreezeBlocked) as exc:
        freeze(ws, by="Pat Example", version="1.0.0", now=NOW)
    assert "invariant check" in exc.value.message
    assert not (paths.templates / "nda").exists()
    assert invariant.check  # the real check ran (no stand-in)


@pytest.mark.req("AUT-7")
@pytest.mark.parametrize(
    "field,value",
    [
        ("party_1_name", "Helios Grid Pte Ltd"),  # the precedent has dots
        ("effective_date", "15 April 2026"),
        ("purpose", "Evaluating a joint venture"),
        ("party_2_signatory_title", "Partner"),
    ],
)
def test_answer_that_does_not_reproduce_the_precedent_is_unexpected(
    tmp_path, field, value
):
    paths, ws = spike2_workspace(tmp_path)
    answers = p1_answers()
    answers[field] = value
    report, stage = run_stages(ws, answers=answers)
    bad = [d for r in report.results for d in r.deviations if d.label == "UNEXPECTED"]
    assert bad and all(d.kind == "text" for d in bad)
    assert any(value in (d.after or "") for d in bad)
    assert stage.status == "blocked"


def _proved_render(tmp_path):
    paths, ws = spike2_workspace(tmp_path)
    report, stage = run_stages(ws)
    assert stage.status == "done"
    render = next((ws.dir / "prove" / "renders" / "src1").glob("*.docx"))
    return ws, render


def _compare(ws, render):
    from coquill_engine.authoring.prove import Expectation, compare

    return compare(
        ws.dir / "sources" / "src1.docx",
        render,
        Expectation("src1", None, None, {}),
    )


@pytest.mark.req("AUT-7")
def test_formatting_change_in_a_render_is_unexpected(tmp_path):
    import zipfile

    ws, render = _proved_render(tmp_path)
    xml = zipfile.ZipFile(render).read("word/document.xml").decode("utf-8")
    t = xml.index("irreparable harm")
    run = max(xml.rfind("<w:r>", 0, t), xml.rfind("<w:r ", 0, t))
    old = xml[run:t]
    if "<w:rPr>" in old:
        new = old.replace("<w:rPr>", "<w:rPr><w:b/>", 1)
    else:
        head = old[: old.index(">") + 1]
        new = old.replace(head, head + "<w:rPr><w:b/></w:rPr>", 1)
    replace_in_part(render, "word/document.xml", old, new)
    kinds = [d.kind for d in _compare(ws, render) if d.label == "UNEXPECTED"]
    assert kinds == ["formatting"]


@pytest.mark.req("AUT-7")
def test_style_part_change_is_unexpected_but_reserialising_is_not(tmp_path):
    """Spike 2 control nc8: a styles.xml change is a part deviation. A
    re-serialised XML declaration (quotes, CRLF) is not (C14N compare)."""
    import zipfile

    ws, render = _proved_render(tmp_path)
    styles = zipfile.ZipFile(render).read("word/styles.xml").decode("utf-8")
    decl = styles[: styles.index("?>") + 2]
    redecl = decl.replace('"', "'") + "\r\n"
    replace_in_part(render, "word/styles.xml", decl, redecl)
    assert [d for d in _compare(ws, render) if d.label == "UNEXPECTED"] == []
    replace_in_part(
        render, "word/styles.xml", "<w:docDefaults>", "<w:docDefaults><w:x/>"
    )
    bad = [d for d in _compare(ws, render) if d.label == "UNEXPECTED"]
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
def test_expectation_is_per_span():
    from coquill_engine.authoring.prove import Expectation
    from coquill_engine.schema.authoring import PlanEntry, TagPlan

    def entry(pid, op, literal, tag, span, block="inline"):
        return PlanEntry("R1", op, pid, list(span), literal, tag, "", block=block)

    plan = TagPlan(
        "src1",
        "x",
        [
            entry(
                "src1/body/0001", "wrap_variable", "[•]", "{{ date_signed }}", (6, 9)
            ),
            entry("src1/body/0002", "remove_scaffolding", "[x]", "", (0, 3)),
            entry("src1/body/0003", "wrap_variable", "Acme", "{{ name }}", (0, 4)),
            entry("src1/body/0004", "wrap_condition", "Clause", "{%p if a %}", (0, 6)),
            entry("src1/body/0005", "remove_alternative", "Unit 2", "", (0, 6), "p"),
            entry("src1/body/0006", "remove_alternative", "[s]", "", (4, 7)),
        ],
    )
    ex = Expectation("src1", plan, None, {"date_signed": "1 May 2030", "name": "X"})
    # a placeholder must read the answer as printed
    assert ex.expected("src1/body/0001", "Dated [•].") == ("Dated 1 May 2030.", ["R1"])
    # scaffolding removed exactly
    assert ex.expected("src1/body/0002", "[x] y")[0] == " y"
    # a precedent value, a condition and a loop unit change nothing
    assert ex.expected("src1/body/0003", "Acme Ltd")[0] == "Acme Ltd"
    assert ex.expected("src1/body/0004", "Clause")[0] == "Clause"
    assert ex.expected("src1/body/0005", "Unit 2")[0] == "Unit 2"
    assert ex.expected("src1/body/0006", "year[s]")[0] == "year"
    # a paragraph no span touches must be reproduced exactly
    assert ex.expected("src1/body/0009", "Anything") == ("Anything", [])
    # another source is not under the base's plan
    assert (
        Expectation("src2", plan, None, {}).expected("src2/body/0002", "[x] y")[0]
        == "[x] y"
    )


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
    from coquill_engine.schema.authoring import ReuseConfirmation, SourceRecord

    ws.record.sources.append(
        SourceRecord(
            "src1",
            SPIKE2_TEMPLATE.name,
            sha(SPIKE2_TEMPLATE),
            SPIKE2_TEMPLATE.stat().st_size,
            NOW,
            role="base",
            origin="hand-tagged NDA",
            reuse=ReuseConfirmation("Pat Example", NOW, "own_form"),
        )
    )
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
    assert any("scaffolding of R14 survives in src1" in (d.reason or "") for d in bad)


@pytest.mark.req("AUT-7")
def test_a_form_with_no_accepted_bracket_or_blank_row_is_refused(tmp_path):
    """A.5: a source recorded as a form must be one: an executed precedent
    recorded as a form (here spike 2's P1, no bracket row) is refused."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove
    from coquill_engine.errors import StateConflict

    from test_prove_support import overlay_text

    paths, ws = spike2_workspace(tmp_path)
    ws.record.sources[0].kind = "form"
    enrich(ws, overlay_text(), now=NOW)
    with pytest.raises(StateConflict) as exc:
        prove(ws, {"src1": p1_answers()}, now=NOW)
    assert "recorded as a blank form" in exc.value.message


@pytest.mark.req("AUT-7")
def test_bare_words_planned_for_a_bracket_are_expected_exactly():
    """RD8: a bracket reworded as an option is planned as the author's bare
    words in a block; S6 expects exactly those words there, and other words
    are UNEXPECTED."""
    from types import SimpleNamespace

    from coquill_engine.authoring.prove import Expectation
    from coquill_engine.schema.authoring import Decision, PlanEntry, TagPlan

    lit = "[Time is of the essence.]"
    plan = TagPlan(
        "src1",
        "x",
        [
            PlanEntry(
                "R1",
                "wrap_variable",
                "src1/body/0001",
                [0, len(lit)],
                lit,
                "Time is critical.",
                lit,
            )
        ],
    )
    row = SimpleNamespace(
        id="R1",
        decision=Decision(
            "accept", "P", NOW, wording={"true": "Time is critical.", "false": ""}
        ),
        evidence=[],
    )
    table = SimpleNamespace(rows=[row])
    ex = Expectation("src1", plan, table, {})
    assert ex.expected("src1/body/0001", lit)[0] == "Time is critical."
    row.decision.wording = {"true": "Time is short.", "false": ""}
    ex = Expectation("src1", plan, table, {})
    assert ex.expected("src1/body/0001", lit)[0] == lit  # not the author's words
