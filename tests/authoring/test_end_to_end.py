"""WP-J: authoring S0-S7 end to end through the real CLI, in subprocesses
(AUT-1, AUT-2's "one fixture of each input type reaches ready" for a blank
bracketed form and a single executed precedent; the adopt path is K's).

Every stage is the real command: ``author intake`` -> ``extract`` ->
``propose`` -> ``decide --check`` -> ``tag`` -> ``enrich`` -> ``prove`` ->
``freeze``, then ``fill`` renders a document from the frozen pack. The
model's parts (proposal rows, the overlay draft, the answer sets) are
scripted bodies; the author's parts (decisions, sign-off) too."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_prove_support import FORM, NOW, P1, REPO, sha

pytest.importorskip("lxml")

QA = (
    "answers: {Q1: designed option, Q2: wording below, Q3: 'no', Q4: as shown, "
    "Q5: %s, Q6: always asked, Q7: free text, Q8: deal fact}"
)


class Cli:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.n = 0
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = os.pathsep.join(
            [str(REPO / "engine"), str(REPO / "vendor")]
        )
        self.env["COQUILL_NOW"] = NOW

    def __call__(self, *argv: str, body: str | None = None):
        args = [sys.executable, "-m", "coquill_engine", *argv]
        args += ["--project", str(self.root), "--json"]
        if body is not None:
            self.n += 1
            f = self.root.parent / f"body_{self.n:02d}.yaml"
            f.write_text(body, encoding="utf-8")
            args += ["--in", str(f)]
        proc = subprocess.run(
            args, capture_output=True, text=True, env=self.env, cwd=self.root
        )
        assert proc.stdout, proc.stderr
        return proc.returncode, json.loads(proc.stdout)


def start(
    tmp_path: Path, source: Path, pack: str, origin: str, kind: str = "precedent"
):
    root = tmp_path / "proj"
    (root / "templates").mkdir(parents=True)
    shutil.copy2(source, tmp_path / source.name)
    cli = Cli(root)
    src = str(tmp_path / source.name)
    code, out = cli(
        "author",
        "intake",
        pack,
        "--source",
        src,
        "--base",
        src,
        body=(
            "turn: 1\nconfirmed_by: Pat Example\nsources:\n"
            f"  {source.name}: {{origin: {origin}, kind: {kind}, share_scope: firm, "
            "reuse: {basis: firm_form, quote: 'our own form, fine to reuse'}}\n!end\n"
        ),
    )
    assert code == 0, out
    code, out = cli("author", "extract", f"author/{pack}")
    assert code == 0, out
    code, out = cli("author", "propose", f"author/{pack}", body="")
    assert code == 0, out
    return root, cli


def decide(root, cli, pack, accept: dict[str, str], turn: int):
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / pack)
    lines = [f"turn: {turn}", "by: Pat Example", "decisions:"]
    for row in table.rows:
        lines.append(f"  {row.id}: " + accept.get(row.id, _default(row)))
    code, out = cli(
        "author",
        "decide",
        f"author/{pack}",
        "--check",
        body="\n".join(lines) + "\n!end\n",
    )
    assert code == 0, out.get("error")
    return table


def finish(root, cli, pack, overlay: str, answers: str):
    code, out = cli("author", "tag", f"author/{pack}")
    assert code == 0, out.get("error")
    code, out = cli("author", "enrich", f"author/{pack}", body=overlay)
    assert code == 0, out.get("error")
    code, out = cli("author", "prove", f"author/{pack}", body=answers)
    assert code == 0, (out.get("error"), out["payload"]["summary"])
    prove_report = out["payload"]
    code, out = cli(
        "author",
        "freeze",
        f"author/{pack}",
        "--version",
        "1.0.0",
        body="turn: 9\nby: Pat Example\n!end\n",
    )
    assert code == 0, out.get("error")
    return prove_report, out["payload"]


def fill_matches_the_pack_test(root, cli, pack):
    """`fill` renders from the frozen pack; its text is the test's expected text."""
    pack_dir = root / "templates" / pack
    answers = pack_dir / "tests" / "coquill_generated_1.answers.yaml"
    code, out = cli("fill", pack, "--answers", str(answers), "--no-pdf")
    assert code == 0, out.get("error")
    txt = next(root / o["path"] for o in out["outputs"] if o["kind"] == "txt")
    expected = (pack_dir / "tests" / "coquill_generated_1.expected.txt").read_text(
        "utf-8"
    )
    assert txt.read_text("utf-8") == expected
    return expected


def ready(root, pack):
    from coquill_engine.schema.common import TemplateStatus
    from coquill_engine.template.overlay import load_overlay

    overlay, findings = load_overlay(root / "templates" / pack / "coquill.yaml")
    assert findings == []
    assert overlay.meta.status is TemplateStatus.READY
    return overlay


@pytest.mark.req("AUT-1", "AUT-2", "AUT-7", "AUT-8", "AUT-9", "AUT-16")
def test_bracketed_form_from_intake_to_ready_and_fill(tmp_path):
    form_before = sha(FORM)
    root, cli = start(
        tmp_path, FORM, "services", "fictitious services form", kind="form"
    )
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / "services")
    by_para = {(r.evidence[0].paragraph_id, r.quote): r.id for r in table.rows}
    rid = {
        "date": _row(table, "src1/body/0001", "[•]"),
        "supplier": _row(table, "src1/body/0002", "[insert name of Supplier]"),
        "address": _row(table, "src1/body/0003", "[address of Customer]"),
        "insurance": _row(table, "src1/body/0007", "[The Supplier shall"),
        "note": _row(table, "src1/body/0008", "[Drafting Note"),
    }
    assert len(by_para) == len(table.rows)
    qa = QA % "only this one"
    decide(
        root,
        cli,
        "services",
        {
            rid[
                "date"
            ]: f"{{action: accept, class: variable, name: agreement_date, {qa}}}",
            rid[
                "supplier"
            ]: f"{{action: accept, class: variable, name: supplier_name, {qa}}}",
            rid[
                "address"
            ]: f"{{action: accept, class: variable, name: customer_address, {qa}}}",
            rid["insurance"]: (
                "{action: accept, class: option, name: has_pi_insurance, wording: "
                "{'true': 'The Supplier shall maintain professional indemnity insurance "
                "of not less than SGD 1,000,000 throughout the term.', "
                "'false': 'No insurance obligation applies.'}, "
                f"wording_origin: model_accepted, {qa}}}"
            ),
            rid["note"]: "{action: accept, class: artefact}",
        },
        turn=2,
    )
    overlay = (
        "turn: 3\noverlay:\n  coquill: 3\n"
        "  meta: {display_name: Services Agreement, category: legal}\n"
        "  fields:\n"
        "    agreement_date: {label: Agreement date, format: d MMMM yyyy}\n"
        "    supplier_name: {label: Supplier}\n"
        "    customer_address: {label: Customer address}\n"
        "    has_pi_insurance: {label: Insurance clause, default: 'true'}\n"
        "accept_defaults: [has_pi_insurance]\nby: Pat Example\n!end\n"
    )
    answers = (
        "turn: 4\nsrc1:\n  agreement_date: 1 March 2027\n"
        "  supplier_name: Example Supplies Pte. Ltd.\n"
        "  customer_address: 1 Example Road, Singapore 000001\n"
        "  has_pi_insurance: 'yes'\n!end\n"
    )
    proof, frozen = finish(root, cli, "services", overlay, answers)
    # S6: the scaffolding the plan removes is KNOWN, nothing UNEXPECTED, and
    # the unseen branch (no insurance) was rendered for reading.
    assert proof["table"][1][0] == "src1" and proof["table"][1][4] == "0"
    # KNOWN: the date, supplier and address placeholders and the drafting
    # note (the insurance clause renders as in the form when answered yes).
    assert int(proof["table"][1][2]) >= 4
    combo = root / "authoring" / "services" / "prove" / "renders" / "combo_01.txt"
    assert "No insurance obligation applies." in combo.read_text("utf-8")
    # S7 Gate 2: the model's accepted wording is shown again.
    assert [r[:2] for r in frozen["table"][1:]] == [
        [rid["insurance"], "false"],
        [rid["insurance"], "true"],
    ]
    assert frozen["table"][1][2] == "No insurance obligation applies."
    ready(root, "services")
    text = fill_matches_the_pack_test(root, cli, "services")
    assert "[insert name of Supplier]" not in text.split("\n")[2]
    assert "Drafting Note" not in text
    # The optional clause both ways, without the form's brackets (hard rule 1).
    tests = root / "templates" / "services" / "tests"
    yes = (tests / "coquill_generated_1.expected.txt").read_text("utf-8")
    no = (tests / "coquill_generated_2.expected.txt").read_text("utf-8")
    assert "\nThe Supplier shall maintain professional indemnity" in yes
    assert "[The Supplier shall" not in yes and "No insurance obligation" not in yes
    assert "No insurance obligation applies." in no and "indemnity" not in no
    assert sha(FORM) == form_before
    ws = json.loads(
        (root / "authoring" / "services" / "workspace.json").read_text("utf-8")
    )
    assert sha(root / "authoring" / "services" / "sources" / "src1.docx") == (
        ws["sources"][0]["sha256"]
    )
    assert all(s["status"] == "done" for s in ws["stages"].values())


@pytest.mark.req("AUT-1", "AUT-2", "AUT-7", "AUT-8", "AUT-9")
def test_single_precedent_from_intake_to_ready_and_fill(tmp_path):
    """Spike 2's executed P1: the model proposes the execution-block values
    (each inside a signal), every occurrence is tagged (Q5), the round trip
    reproduces P1, and no party's value leaks into the pack."""
    p1_before = sha(P1)
    root, cli = start(tmp_path, P1, "mnda", "executed NDA, fictitious parties")
    spans = [
        ("0027", 12, 33, "discloser_name", "text"),
        ("0031", 16, 28, "discloser_signatory_name", "text"),
        ("0031", 30, 53, "discloser_signatory_title", "text"),
        ("0033", 6, 19, "discloser_signature_date", "date"),
        ("0034", 12, 36, "recipient_name", "text"),
        ("0038", 16, 28, "recipient_signatory_name", "text"),
        ("0038", 30, 46, "recipient_signatory_title", "text"),
        ("0040", 6, 19, "recipient_signature_date", "date"),
    ]
    rows = "".join(
        f"  - {{where: {{paragraph: src1/body/{p}, span: [{a}, {b}]}}, "
        f"class: variable, name: {n}, type: {t}}}\n"
        for p, a, b, n, t in spans
    )
    code, out = cli(
        "author", "propose", "author/mnda", body=f"turn: 2\nrows:\n{rows}!end\n"
    )
    assert code == 0, out
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / "mnda")
    qa = QA % "every occurrence"
    accept = {
        r.id: f"{{action: accept, class: variable, {qa}}}"
        for r in table.rows
        if r.proposed_by == "model"
    }
    assert len(accept) == 8
    decide(root, cli, "mnda", accept, turn=3)
    overlay = (
        "turn: 4\ncoquill: 3\nmeta: {display_name: Mutual NDA, category: legal}\n"
        "fields:\n  discloser_name: {label: Disclosing party}\n"
        "  recipient_name: {label: Receiving party}\n!end\n"
    )
    answers = (
        "turn: 5\nsrc1:\n  discloser_name: Helios Grid Pte. Ltd.\n"
        "  discloser_signatory_name: Tan Wei Ling\n"
        "  discloser_signatory_title: Chief Executive Officer\n"
        "  discloser_signature_date: 14 April 2026\n"
        "  recipient_name: Baker & Finch Energy LLP\n"
        "  recipient_signatory_name: Marcus Finch\n"
        "  recipient_signatory_title: Managing Partner\n"
        "  recipient_signature_date: 15 April 2026\n!end\n"
    )
    proof, frozen = finish(root, cli, "mnda", overlay, answers)
    assert proof["table"][1][4] == "0"
    ready(root, "mnda")
    text = fill_matches_the_pack_test(root, cli, "mnda")
    for value in ("Helios", "Baker & Finch", "Tan Wei Ling", "Marcus Finch"):
        assert value not in text
        for f in (root / "templates" / "mnda").rglob("*"):
            if f.is_file() and f.suffix != ".docx":
                assert value not in f.read_text("utf-8"), f
    assert sha(P1) == p1_before


def _default(row) -> str:
    """Rows the scripted author does not take as variables: a bracket of the
    form keeps its words without the brackets (one_off: Gate 1 does not let
    a bracket stay in a template); anything else is rejected."""
    if any((e.signal or "").startswith("bracket") for e in row.evidence):
        return (
            "{action: accept, class: one_off, answers: {Q1: negotiated, Q2: nothing}}"
        )
    return "reject"


def _row(table, pid: str, quote_start: str) -> str:
    """The code row at ``pid`` whose base literal starts with ``quote_start``."""
    from coquill_engine.authoring import proposal as prop

    hits = []
    for r in table.rows:
        if not r.evidence or r.evidence[0].paragraph_id != pid:
            continue
        if r.evidence[0].text.startswith(quote_start) or (
            r.where.span and quote_start in r.quote
        ):
            hits.append(r)
    hits.sort(key=lambda r: (r.where.span or [0])[0])
    assert hits, (pid, quote_start, [(r.id, r.quote) for r in table.rows])
    exact = [r for r in hits if r.evidence[0].text.startswith(quote_start)]
    return (exact or hits)[0].id


def _copy(root: Path, tmp_path: Path, name: str):
    dst = tmp_path / name / "proj"
    shutil.copytree(root, dst)
    return dst, Cli(dst)


def _tamper_plan(root: Path, pack: str) -> None:
    plan = root / "authoring" / pack / "plan.json"
    text = plan.read_text("utf-8")
    assert "{{ supplier_name }}" in text
    plan.write_text(
        text.replace("{{ supplier_name }}", "{{ supplier_name }} or its nominee", 1),
        encoding="utf-8",
    )


@pytest.mark.req("AUT-7", "AUT-6", "AUT-4")
def test_tampering_after_gate1_and_tag_is_refused_at_s5_s6_s7(tmp_path):
    """The verifier's cases through the real commands: the template edited
    after `author tag`, and plan.json edited after Gate 1, are refused by
    enrich, prove and freeze. Also finding 5: the bracketed optional clause
    accepted as a whole-paragraph option with empty wording proves clean."""
    root, cli = start(
        tmp_path, FORM, "services", "fictitious services form", kind="form"
    )
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / "services")
    qa = QA % "only this one"
    decide(
        root,
        cli,
        "services",
        {
            _row(table, "src1/body/0002", "[insert name of Supplier]"): (
                f"{{action: accept, class: variable, name: supplier_name, {qa}}}"
            ),
            _row(table, "src1/body/0007", "[The Supplier shall"): (
                "{action: accept, class: option, name: has_pi_insurance, "
                f"wording: {{'true': '', 'false': ''}}, {qa}}}"
            ),
        },
        turn=2,
    )
    code, out = cli("author", "tag", "author/services")
    assert code == 0, out.get("error")
    overlay = (
        "coquill: 3\nfields:\n  supplier_name: {label: Supplier}\n"
        "  has_pi_insurance: {label: Insurance clause}\n!end\n"
    )
    answers = (
        "src1:\n  supplier_name: Example Supplies Pte. Ltd.\n"
        "  has_pi_insurance: 'yes'\n!end\n"
    )

    # S5: an edited template (finding 1), an edited plan (H's binding)
    r1, c1 = _copy(root, tmp_path, "t5")
    from test_prove_support import replace_in_part

    replace_in_part(
        r1 / "authoring" / "services" / "build" / "template.docx",
        "word/document.xml",
        "within thirty (30) days",
        "within ninety (90) days",
    )
    code, out = c1("author", "enrich", "author/services", body=overlay)
    assert code == 13 and out["error"]["code"] == "E_INVARIANT", out
    r2, c2 = _copy(root, tmp_path, "p5")
    _tamper_plan(r2, "services")
    code, out = c2("author", "enrich", "author/services", body=overlay)
    assert code == 13 and out["error"]["code"] == "E_GATE1", out

    code, out = cli("author", "enrich", "author/services", body=overlay)
    assert code == 0, out.get("error")
    r3, c3 = _copy(root, tmp_path, "p6")
    _tamper_plan(r3, "services")
    code, out = c3("author", "prove", "author/services", body=answers)
    assert code == 13 and out["error"]["code"] == "E_GATE1", out

    code, out = cli("author", "prove", "author/services", body=answers)
    assert code == 0, (out.get("error"), out["payload"]["summary"])  # finding 5
    r4, c4 = _copy(root, tmp_path, "p7")
    _tamper_plan(r4, "services")
    code, out = c4(
        "author",
        "freeze",
        "author/services",
        "--version",
        "1.0.0",
        body="by: Pat Example\n!end\n",
    )
    assert code == 13 and out["error"]["code"] == "E_GATE1", out
    assert not (r4 / "templates" / "services").exists()
    r5, c5 = _copy(root, tmp_path, "t7")
    replace_in_part(
        r5 / "authoring" / "services" / "build" / "template.docx",
        "word/document.xml",
        "within thirty (30) days",
        "within thirty (30) days and {{ supplier_name }} may charge interest at "
        "24% per annum",
    )
    code, out = c5(
        "author",
        "freeze",
        "author/services",
        "--version",
        "1.0.0",
        body="by: Pat Example\n!end\n",
    )
    assert code == 13 and out["error"]["code"] == "E_INVARIANT", out
    assert not (r5 / "templates" / "services").exists()
    code, out = cli(
        "author",
        "freeze",
        "author/services",
        "--version",
        "1.0.0",
        body="by: Pat Example\n!end\n",
    )
    assert code == 0, out.get("error")


@pytest.mark.req("AUT-1", "AUT-8")
def test_a_precedent_with_one_accepted_option_reaches_ready(tmp_path):
    """A precedent whose only accepted row is an option (no variable) is a
    legitimate template: it freezes, with the leak line's warning."""
    from test_prove_support import p1_answers  # noqa: F401 - shared fixtures

    root, cli = start(tmp_path, P1, "opt", "executed NDA, fictitious parties")
    from coquill_engine.authoring import proposal as prop

    table = prop.load_table(root / "authoring" / "opt")
    text = {
        p.id: p.text for p in prop.load_models(root / "authoring" / "opt")[0].paragraphs
    }
    pid = "src1/body/0027"
    span = [0, len(text[pid])]
    code, out = cli(
        "author",
        "propose",
        "author/opt",
        body=f"turn: 2\nrows:\n  - {{where: {{paragraph: {pid}, span: [{span[0]}, "
        f"{span[1]}]}}, class: option, name: has_party_line}}\n!end\n",
    )
    assert code == 0, out
    table = prop.load_table(root / "authoring" / "opt")
    qa = QA % "only this one"
    accept = {
        r.id: (
            "{action: accept, class: option, name: has_party_line, "
            f"wording: {{'true': '', 'false': ''}}, {qa}}}"
        )
        for r in table.rows
        if r.proposed_by == "model"
    }
    decide(root, cli, "opt", accept, turn=3)
    overlay = "turn: 4\ncoquill: 3\nmeta: {display_name: NDA}\n!end\n"
    answers = "turn: 5\nsrc1:\n  has_party_line: 'yes'\n!end\n"
    _proof, frozen = finish(root, cli, "opt", overlay, answers)
    ready(root, "opt")
    assert any("no values to guard from 1 precedent" in s for s in frozen["summary"])
