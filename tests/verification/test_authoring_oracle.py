"""Authoring oracle: `author intake ... freeze`, `adopt`, `fill`, through the CLI.

Ported from the independent verifier's scripts. The bracketed form
(`tests/authoring/fixtures/bracketed_form.docx`), the two spike 1 drafts and
the spike 2 executed NDA are read by path; every other document is built in
code. Results are read back with zipfile/lxml and from the workspace files,
never through the engine's own objects.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from oracle_author import (
    ANSWERS,
    CA_OVERLAY,
    FORM,
    FREEZE,
    MNDA_HEAD,
    ONE,
    OVERLAY,
    QA,
    SPECIAL,
    V_,
    Cli,
    ca_answers,
    copy_ws,
    decide_all,
    fill,
    frozen_texts,
    intake,
    is_ready,
    mnda_run,
    mnda_to_s4,
    mutate,
    one_clause_pair,
    paras,
    run_stages,
    services_to_s4,
    spike1_to_s4,
    stage,
    sub1,
    unexpected,
)

REPO = Path(__file__).resolve().parents[2]
P7 = REPO / "tests" / "corpus" / "word_engineering" / "metadata" / "p7_src.docx"
THIRTY = "within thirty (30) days"


def _err(out: str) -> str:
    return " | ".join(
        l[:260]
        for l in out.splitlines()
        if l.startswith(("error", "summary: UNEXP", "hint"))
    )


def _no_pack(root, pack="t") -> bool:
    return not (root / "templates" / pack).exists()


def _edit_built_template(root, pack="t"):
    mutate(
        root / "authoring" / pack / "build" / "template.docx",
        "word/document.xml",
        sub1(THIRTY, "within ninety (90) days"),
    )


# ------------------------------------------------------------- shared workspaces


@pytest.fixture(scope="module")
def svc_s4(tmp_path_factory):
    """The bracketed form after Gate 1 and `author tag`."""
    root, cli = services_to_s4(tmp_path_factory.mktemp("svc"))
    return root


@pytest.fixture(scope="module")
def svc_proposed(tmp_path_factory):
    """The bracketed form after intake, extract and propose (Gate 1 not yet run)."""
    root, cli = intake(tmp_path_factory.mktemp("prop"), "w", [FORM])
    return root


@pytest.fixture(scope="module")
def ca_s5(tmp_path_factory):
    """The two spike 1 drafts through S5, milestone dates as text so S6 can pass."""
    base = tmp_path_factory.mktemp("ca")
    root, cli = spike1_to_s4(base, "ca", due_type="text")
    rc, out = stage(cli, "ca", "enrich", CA_OVERLAY)
    assert rc == 0, out[:600]
    return root


@pytest.fixture(scope="module")
def mnda_s4(tmp_path_factory):
    root, cli = mnda_to_s4(tmp_path_factory.mktemp("mnda"))
    return root


def _ws(src, tmp_path, name="w"):
    root, cli = copy_ws(src, tmp_path / name)
    return root, cli


# ---------------------------------------------------------------------- A1


@pytest.mark.req("AUT-4", "AUT-7")
def test_a1_template_edited_after_tag_is_refused_at_enrich(svc_s4, tmp_path):
    """A1 Editing authoring/<ws>/build/template.docx after `author tag` is refused at enrich."""
    root, cli = _ws(svc_s4, tmp_path)
    _edit_built_template(root)
    rc, out = stage(cli, "t", "enrich", OVERLAY)
    assert rc != 0, out[:400]
    assert _no_pack(root)


@pytest.mark.req("AUT-4", "AUT-7")
def test_a1_template_edited_after_tag_is_refused_at_prove(svc_s4, tmp_path):
    """A1 Editing authoring/<ws>/build/template.docx after `author tag` is refused at prove."""
    root, cli = _ws(svc_s4, tmp_path)
    assert stage(cli, "t", "enrich", OVERLAY)[0] == 0
    _edit_built_template(root)
    rc, out = stage(cli, "t", "prove", ANSWERS)
    assert rc != 0, out[:400]


@pytest.mark.req("AUT-4", "AUT-7")
def test_a1_template_edited_after_tag_is_refused_at_freeze(svc_s4, tmp_path):
    """A1 Editing authoring/<ws>/build/template.docx after `author tag` is refused at freeze."""
    root, cli = _ws(svc_s4, tmp_path)
    assert stage(cli, "t", "enrich", OVERLAY)[0] == 0
    assert stage(cli, "t", "prove", ANSWERS)[0] == 0
    _edit_built_template(root)
    rc, out = stage(cli, "t", "freeze", FREEZE, version=True)
    assert rc != 0, out[:400]
    assert _no_pack(root), "a pack was written from an edited template"


# ---------------------------------------------------------------------- A2


def _gate1_done(tmp_path, special=None):
    root, cli = intake(tmp_path, "g1", [FORM])
    rc, out = decide_all(root, cli, "t", special or SPECIAL, ONE)
    assert rc == 0, out[:500]
    return root, cli


def _edit_plan(root, fn):
    p = root / "authoring" / "t" / "plan.json"
    plan = json.loads(p.read_text("utf-8"))
    fn(plan)
    p.write_text(json.dumps(plan, indent=1), encoding="utf-8")


@pytest.mark.req("AUT-4", "AUT-7")
def test_a2_a_forged_tag_in_plan_json_is_refused_at_tag(tmp_path):
    """A2 Editing plan.json after Gate 1 (a forged tag with wording_origin: author) is refused at `author tag`."""
    root, cli = _gate1_done(tmp_path)

    def forge(plan):
        for e in plan["entries"]:
            if e["tag"] == "{{ supplier_name }}":
                e["tag"] = (
                    "{{ supplier_name }} (acting solely as agent and without liability)"
                )
                e["wording_origin"] = "author"
                return
        raise AssertionError("no supplier_name entry in the plan")

    _edit_plan(root, forge)
    rc, out = stage(cli, "t", "tag")
    assert rc != 0, out[:400]
    assert not (root / "authoring/t/build/template.docx").exists()


@pytest.mark.req("AUT-4", "AUT-7")
def test_a2_an_appended_remove_scaffolding_entry_is_refused_at_tag(tmp_path):
    """A2 Editing plan.json after Gate 1 (an appended remove_scaffolding entry) is refused at `author tag`."""
    root, cli = _gate1_done(tmp_path, SPECIAL | {"R018": "reject"})

    def append(plan):
        src = next(
            x
            for x in plan["entries"]
            if x["op"] == "remove_scaffolding" and x.get("block") == "p"
        )
        e = dict(src)
        t = "The Supplier warrants that it holds every licence that the Services require in [Singapore]."
        e.update(
            row_id="R015",
            paragraph_id="src1/body/0013",
            end_paragraph_id="src1/body/0013",
            span=[0, len(t)],
            literal=t,
            expected_paragraph_text=t,
        )
        plan["entries"].append(e)

    _edit_plan(root, append)
    rc, out = stage(cli, "t", "tag")
    assert rc != 0, out[:400]
    assert not (root / "authoring/t/build/template.docx").exists()


# ---------------------------------------------------------------------- A3


def _a3_prove(ca_s5, tmp_path, edits, name):
    root, cli = _ws(ca_s5, tmp_path, name)
    rc0, out0 = stage(cli, "ca", "prove", ca_answers(turn=6))
    assert rc0 == 0, "the faithful answers must prove clean first: " + _err(out0)
    root, cli = _ws(ca_s5, tmp_path, name + "x")
    rc, out = stage(cli, "ca", "prove", ca_answers(turn=6, edits=edits))
    return root, cli, rc, out


@pytest.mark.req("AUT-5", "AUT-7")
@pytest.mark.parametrize(
    "case,edits",
    [
        ("changed_title", [("title: Vendor shortlist", "title: Vendor longlist")]),
        (
            "dropped_milestone",
            [
                (
                    '    - {number: "3.3", title: Final report, description: Written feasibility report and board presentation, due_date: 31 March 2026}\n',
                    "",
                )
            ],
        ),
        ("wrong_date", [("due_date: 31 March 2026", "due_date: 31 May 2026")]),
    ],
)
def test_a3_a_wrong_s6_answer_is_unexpected_and_blocks_freeze(
    ca_s5, tmp_path, case, edits
):
    """A3 On the two spike1 drafts, a wrong S6 answer (a changed milestone title, a dropped milestone, a wrong date) is UNEXPECTED and blocks freeze."""
    root, cli, rc, out = _a3_prove(ca_s5, tmp_path, edits, case)
    assert rc != 0, "a wrong answer proved clean"
    assert "UNEXPECTED" in out, out[:600]
    assert unexpected(root, "ca"), "roundtrip.json lists no UNEXPECTED deviation"
    rc, out = stage(cli, "ca", "freeze", FREEZE, version=True)
    assert rc != 0, "freeze passed after an UNEXPECTED deviation"
    assert _no_pack(root, "ca")


# ---------------------------------------------------------------------- A4


@pytest.mark.req("AUT-5", "AUT-6")
def test_a4_a_form_saved_word_style_goes_from_intake_to_fill(tmp_path):
    """A4 A form rewritten Word-style (double-quoted XML declaration, CRLF) goes from intake to `fill`."""
    decl = lambda x: x.replace(
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>\n",
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n',
        1,
    )
    root, cli = services_to_s4(tmp_path, "a4", mut=("word/styles.xml", decl))
    done = run_stages(cli)
    assert done.get("freeze", (1, ""))[0] == 0, {k: _err(v[1]) for k, v in done.items()}
    assert is_ready(root)
    rc, out, docx = fill(
        cli,
        root,
        "t",
        "supplier_name: Kestrel Analytics Pte. Ltd.\ncustomer_address: 9 Imaginary Lane\n",
    )
    assert rc == 0 and docx is not None, out
    assert any("Kestrel Analytics Pte. Ltd." in p for p in paras(docx))


# ---------------------------------------------------------------------- A5


_PRINTING_LABELS = (
    "    governing_law:\n      label: Governing law\n      type: choice\n      display: label\n"
    "      choices:\n        sg: {label: Singapore}\n"
    '        ny: {label: "New York law, and the Recipient irrevocably waives any right to seek injunctive relief; the governing"}\n'
)


@pytest.mark.req("AUT-8", "AUT-9")
def test_a5_a_printing_choice_label_without_an_origin_blocks_freeze(mnda_s4, tmp_path):
    """A5 A `display: label` choice label with no recorded origin blocks freeze."""
    root, cli = _ws(mnda_s4, tmp_path)
    done = mnda_run(
        cli, MNDA_HEAD + _PRINTING_LABELS + "by: Vera Verifier\n!end\n", gov="sg"
    )
    assert (
        "freeze" not in done or done["freeze"][0] != 0
    ), "a pack froze with unattributed printing labels"
    assert _no_pack(root, "mnda")


# ---------------------------------------------------------------------- A6


_IDENTIFIERS = [
    b"Jane Partner",
    b"Helios Grid",
    b"ClientX_Precedent",
    b"ACTIVE/123456.1",
    b"HEL-0042",
    b"00A1B2C3",
    b"NDA - Helios",
]


def _identifiers_in(path: Path) -> set[str]:
    import zipfile

    found = set()
    blobs = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            blobs = [z.read(n) for n in z.namelist()]
    else:
        blobs = [path.read_bytes()]
    for d in blobs:
        for i in _IDENTIFIERS:
            if i in d:
                found.add(i.decode())
    return found


@pytest.mark.req("AUT-9", "ENG-18")
def test_a6_after_adopt_and_freeze_no_pack_file_holds_the_sources_identifiers(tmp_path):
    """A6 After `adopt` then freeze, no file under templates/<pack>/ holds the source's client identifiers."""
    root = tmp_path / "proj"
    (root / "templates" / "p7").mkdir(parents=True)
    shutil.copy2(P7, root / "templates/p7/p7.docx")
    cli = Cli(root)
    body = (
        "turn: 1\nconfirmed_by: Vera Verifier\nsources:\n"
        '  p7.docx: {origin: "probe", share_scope: firm, reuse: {basis: firm_form, quote: "our own form"}}\n!end\n'
    )
    rc, out = cli("adopt", "p7", body=body)
    assert rc == 0, out[:500]
    enrich = (
        "turn: 2\noverlay:\n  coquill: 3\n  meta: {display_name: P7, category: general}\n"
        "  fields:\n    party: {label: Party}\nby: Vera Verifier\n!end\n"
    )
    assert cli("author", "enrich", "author/p7", body=enrich)[0] == 0
    assert (
        cli(
            "author",
            "prove",
            "author/p7",
            body="turn: 3\nsrc1: {party: Sample Party Ltd}\n!end\n",
        )[0]
        == 0
    )
    rc, out = cli(
        "author",
        "freeze",
        "author/p7",
        "--version",
        "1.0.0",
        body="turn: 4\nby: Vera Verifier\n!end\n",
    )
    assert rc == 0, _err(out)
    left = {
        str(f.relative_to(root / "templates/p7")): sorted(_identifiers_in(f))
        for f in (root / "templates/p7").rglob("*")
        if f.is_file() and _identifiers_in(f)
    }
    assert not left, f"client identifiers remain in the pack: {left}"


# ---------------------------------------------------------------------- A7


@pytest.mark.req("AUT-8", "AUT-9")
def test_a7_an_unaccepted_default_blocks_freeze(mnda_s4, tmp_path):
    """A7 An unaccepted default blocks freeze."""
    root, cli = _ws(mnda_s4, tmp_path, "bad")
    ov = (
        MNDA_HEAD
        + "    nda_term: {label: Term, default: '99 years, renewable at the sole option of the Discloser,'}\n"
        + "by: Vera Verifier\n!end\n"
    )
    done = mnda_run(cli, ov)
    assert done.get("freeze", (1, ""))[0] != 0, "froze with a default nobody accepted"
    assert _no_pack(root, "mnda")
    # control: the same default, accepted, freezes
    root2, cli2 = _ws(mnda_s4, tmp_path, "good")
    ov2 = ov.replace(
        "by: Vera Verifier", "accept_defaults: [nda_term]\nby: Vera Verifier"
    )
    assert mnda_run(cli2, ov2).get("freeze", (1, ""))[0] == 0


# ---------------------------------------------------------------------- A8


@pytest.mark.req("AUT-6", "AUT-7")
def test_a8_a_failed_invariant_check_names_a_paragraph_id(svc_s4, tmp_path):
    """A8 A failed invariant check names a paragraph id in its text response."""
    root, cli = _ws(svc_s4, tmp_path)
    _edit_built_template(root)
    rc, out = cli("author", "verify", "author/t")
    assert rc != 0, out[:400]
    assert re.search(r"\bsrc\d+/body/\d{4}\b", out), out[:800]


# ---------------------------------------------------------------------- A9


@pytest.mark.req("AUT-4", "AUT-5")
def test_a9_gate_1_refuses_a_decision_on_an_unknown_row(svc_proposed, tmp_path):
    """A9 Gate 1 refuses with an unknown row."""
    root, cli = _ws(svc_proposed, tmp_path)
    body = "turn: 3\nby: Vera Verifier\ndecisions:\n  R999: accept\n!end\n"
    rc, out = cli("author", "decide", "author/t", "--check", body=body)
    assert rc != 0
    assert "R999" in out


@pytest.mark.req("AUT-4", "AUT-5")
@pytest.mark.parametrize("key", ["all", "'*'", "R001-R028"])
def test_a9_gate_1_refuses_a_bulk_decision(svc_proposed, tmp_path, key):
    """A9 Gate 1 refuses a bulk decision."""
    root, cli = _ws(svc_proposed, tmp_path, "b")
    body = f"turn: 3\nby: Vera Verifier\ndecisions:\n  {key}: accept\n!end\n"
    rc, out = cli("author", "decide", "author/t", "--check", body=body)
    assert rc != 0, out[:400]
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    assert all(
        not (r.get("decision") or {}).get("action") for r in tbl["rows"]
    ), "a bulk decision was recorded"


# ------------------------------------------------------------ OPEN: AO1 to AO7


def _row_with_signal(root, signal_part, pack="t"):
    tbl = json.loads((root / f"authoring/{pack}/proposal.json").read_text("utf-8"))
    hits = [
        r
        for r in tbl["rows"]
        if any(signal_part in str(e.get("signal")) for e in r["evidence"])
        and "cheque" in (r.get("quote") or "").lower()
    ]
    assert hits, [(r["id"], r.get("quote")) for r in tbl["rows"]]
    return hits[0]["id"]


@pytest.mark.xfail(
    strict=True,
    reason="AO1: an alternatives bracket accepted as a choice is blocked at S6 (UNEXPECTED), so it never reaches ready",
)
@pytest.mark.req("AUT-5", "AUT-7")
def test_ao1_an_alternatives_bracket_accepted_as_a_choice_reaches_ready(tmp_path):
    """AO1 ACCEPT: on bracketed_form.docx the alternatives bracket (row R016, "[cheque / bank transfer]") accepted as a choice reaches `ready`, and `fill` renders each choice."""
    root, cli = intake(tmp_path, "ao1", [FORM])
    rid = _row_with_signal(root, "alternatives")
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: payment_method, type: choice, "
        f"wording: {{cheque: cheque, bank_transfer: bank transfer}}, {QA}}}"
    )
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, _err(out)
    assert stage(cli, "t", "tag")[0] == 0
    answers = ANSWERS.replace("!end\n", "  payment_method: cheque\n!end\n")
    done = run_stages(cli, answers=answers)
    assert done.get("freeze", (1, ""))[0] == 0, {k: _err(v[1]) for k, v in done.items()}
    assert is_ready(root)
    for key, words in (("cheque", "cheque"), ("bank_transfer", "bank transfer")):
        rc, out, docx = fill(
            cli,
            root,
            "t",
            "supplier_name: Kestrel Analytics Pte. Ltd.\ncustomer_address: 9 Imaginary Lane\n"
            f"payment_method: {key}\n",
            name=f"{key}.yaml",
        )
        assert rc == 0 and docx is not None, out
        pay = [p for p in paras(docx) if p.startswith("Payment shall be made by")]
        assert pay and pay[0].startswith(f"Payment shall be made by {words}"), pay


@pytest.mark.xfail(
    strict=True,
    reason="AO2: a clause present in only one source, decided one-off or rejected, is UNEXPECTED at S6",
)
@pytest.mark.req("AUT-5", "AUT-7")
@pytest.mark.parametrize("decision", ["reject", "one_off"])
@pytest.mark.parametrize("base_has_clause", [True, False])
def test_ao2_a_clause_in_only_one_document_reaches_ready(
    tmp_path, base_has_clause, decision
):
    """AO2 ACCEPT: two documents that differ by one clause present only in one, with the clause row decided as a one-off or rejected, reach `ready` with either document as base."""
    root, cli, special, (b1, b2) = one_clause_pair(
        tmp_path, "pair", base_has_clause=base_has_clause, decision=decision
    )
    ov = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Order, category: legal}\n"
        "  fields:\n    buyer_name: {label: Buyer}\nby: Vera Verifier\n!end\n"
    )
    ans = f"turn: 6\nsrc1:\n  buyer_name: {b1}\nsrc2:\n  buyer_name: {b2}\n!end\n"
    done = run_stages(cli, "ord", ov, ans)
    assert done.get("freeze", (1, ""))[0] == 0, {k: _err(v[1]) for k, v in done.items()}
    assert is_ready(root, "ord")


def _ca_leaks(
    ca_s5, tmp_path, name, help_text=None, field="client_address", date_type=None
):
    root, cli = _ws(ca_s5, tmp_path, name)
    if help_text is not None:
        ov = CA_OVERLAY.replace("turn: 5", "turn: 15").replace(
            "    milestones:",
            f"    {field}: {{label: X, help: {json.dumps(help_text)}}}\n    milestones:",
        )
        rc, out = stage(cli, "ca", "enrich", ov)
        assert rc == 0, _err(out)
    rc, out = stage(cli, "ca", "prove", ca_answers(turn=16))
    assert rc == 0, _err(out)
    rc, o = cli(
        "author",
        "freeze",
        "author/ca",
        "--version",
        "1.0.0",
        body="turn: 19\nby: Vera Verifier\n!end\n",
        js=True,
    )
    details = (
        ((o.get("error") or {}).get("details") or {}) if isinstance(o, dict) else {}
    )
    return root, rc, o, details.get("leaks") or []


@pytest.mark.xfail(
    strict=True,
    reason="AO3: the freeze leak check flags the engine's own generated test text for the spike 1 pair",
)
@pytest.mark.req("AUT-5", "AUT-9")
def test_ao3_the_spike_1_pair_reaches_ready_with_no_overlay_workaround(ca_s5, tmp_path):
    """AO3 ACCEPT: the spike 1 pair reaches `ready` with no overlay workaround."""
    root, rc, o, leaks = _ca_leaks(ca_s5, tmp_path, "plain")
    assert rc == 0, json.dumps(leaks)[:300]
    assert is_ready(root, "ca")


@pytest.mark.xfail(
    strict=True,
    reason="AO3: ordinary help text is flagged by the leak check",
)
@pytest.mark.req("AUT-9")
def test_ao3_ordinary_help_text_passes_the_leak_check(ca_s5, tmp_path):
    """AO3 ACCEPT: ordinary help text ("Usually Singapore law for Singapore companies") passes the leak check."""
    root, rc, o, leaks = _ca_leaks(
        ca_s5,
        tmp_path,
        "help",
        "Usually Singapore law for Singapore companies",
        "governing_law",
    )
    flagged = [l for l in leaks if l["file"].endswith("coquill.yaml")]
    assert not flagged, flagged


@pytest.mark.xfail(
    strict=True,
    reason="AO4: a long sentence used as a choice key prints without an origin and is not refused at enrich",
)
@pytest.mark.req("AUT-8", "AUT-9")
def test_ao4_choice_keys_that_would_print_need_an_origin(mnda_s4, tmp_path):
    """AO4 Choice keys that would print (a long sentence as a choice key) need an origin or are refused at enrich."""
    root, cli = _ws(mnda_s4, tmp_path)
    ov = (
        MNDA_HEAD
        + "    governing_law:\n      type: choice\n      choices:\n"
        + "        'Singapore': {label: SG}\n"
        + "        'New York law, and the Recipient irrevocably waives injunctive relief; the governing': {label: NY}\n"
        + "by: Vera Verifier\n!end\n"
    )
    rc, out = stage(cli, "mnda", "enrich", ov)
    assert rc != 0, "enrich accepted a sentence as a choice key with no origin"


_PAY_OLD = "Payment shall be made by [cheque/bank transfer] (delete as appropriate)."


def _payment_paragraphs(root):
    return [
        p
        for p in paras(root / "authoring/t/build/template.docx")
        if p.startswith("Payment shall")
    ]


@pytest.mark.req("AUT-6", "AUT-7")
def test_ao5_a_delete_as_appropriate_instruction_leaves_no_stray_punctuation(tmp_path):
    """AO5 "... [cheque / bank transfer] (Delete as appropriate.)" leaves no "(.)"."""
    new = "Payment shall be made by [cheque / bank transfer] (Delete as appropriate.)"
    root, cli = services_to_s4(
        tmp_path, "ao5", mut=("word/document.xml", sub1(_PAY_OLD, new))
    )
    pay = _payment_paragraphs(root)
    assert pay, "the payment paragraph is gone"
    assert "(.)" not in pay[0] and "()" not in pay[0], pay


@pytest.mark.req("AUT-6", "AUT-7")
def test_ao5_a_rejected_bracket_beside_an_instruction_row_is_unchanged(tmp_path):
    """AO5 a rejected bracket row beside an instruction row is unchanged."""
    new = "Payment shall be made by [cheque/bank transfer] [delete as appropriate]."
    root, cli = intake(
        tmp_path, "ao5b", [FORM], mut=("word/document.xml", sub1(_PAY_OLD, new))
    )
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    special = dict(SPECIAL)
    for r in tbl["rows"]:
        q = (r.get("quote") or "").lower()
        if "cheque" in q and "delete" not in q:
            special[r["id"]] = "reject"
        elif "delete as appropriate" in q:
            special[r["id"]] = "{action: accept, class: artefact}"
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, _err(out)
    assert stage(cli, "t", "tag")[0] == 0
    pay = _payment_paragraphs(root)
    assert pay and "[cheque/bank transfer]" in pay[0], pay
    assert "delete as appropriate" not in pay[0].lower(), pay


_HELP_LEAKS = [
    ("merlion_name", "e.g. Merlion", "governing_law"),
    ("account_digits", "account 0039182745", "governing_law"),
]


@pytest.mark.xfail(
    strict=True,
    reason="AO6: a help text holding a source's name or its account number without dashes is not flagged by the leak check",
)
@pytest.mark.req("AUT-9", "ENG-18")
@pytest.mark.parametrize("name,help_text,field", _HELP_LEAKS)
def test_ao6_help_holding_a_sources_value_is_refused_by_the_leak_check(
    ca_s5, tmp_path, name, help_text, field
):
    """AO6 A `help:` containing "e.g. Merlion" or the source's account number without dashes is refused by the leak check."""
    root, rc, o, leaks = _ca_leaks(ca_s5, tmp_path, name, help_text, field)
    flagged = [l for l in leaks if l["file"].endswith("coquill.yaml")]
    assert flagged, f"help {help_text!r} not flagged; leaks={leaks}"
    assert rc != 0


@pytest.mark.xfail(
    strict=True,
    reason="AO7: freeze trusts prove/roundtrip.json instead of re-running the round trip",
)
@pytest.mark.req("AUT-5", "AUT-7")
def test_ao7_forging_the_round_trip_record_does_not_let_freeze_pass(tmp_path):
    """AO7 Deleting the UNEXPECTED entries from prove/roundtrip.json and marking S6 done does not let freeze pass (freeze re-runs the round trip)."""
    root, cli = intake(tmp_path, "ao7", [FORM])
    tbl = json.loads((root / "authoring/t/proposal.json").read_text("utf-8"))
    special = dict(SPECIAL)
    for r in tbl["rows"]:
        if (r["evidence"][0].get("text") or "").startswith("[The Supplier shall"):
            special[r["id"]] = (
                "{action: accept, class: option, name: has_pi_insurance, "
                f"wording: {{'true': '', 'false': ''}}, {QA}}}"
            )
    assert decide_all(root, cli, "t", special, ONE)[0] == 0
    assert stage(cli, "t", "tag")[0] == 0
    assert (
        stage(
            cli,
            "t",
            "enrich",
            OVERLAY.replace(
                "    customer_address: {label: Customer address}\n",
                "    customer_address: {label: Customer address}\n    has_pi_insurance: {label: Insurance}\n",
            ),
        )[0]
        == 0
    )
    rc, out = stage(
        cli, "t", "prove", ANSWERS.replace("!end\n", "  has_pi_insurance: 'no'\n!end\n")
    )
    assert rc != 0 and unexpected(root), "setup: the wrong answer must block S6"
    rt = root / "authoring/t/prove/roundtrip.json"
    r = json.loads(rt.read_text("utf-8"))
    for res in r["results"]:
        res["deviations"] = [d for d in res["deviations"] if d["label"] != "UNEXPECTED"]
    rt.write_text(json.dumps(r, indent=1), encoding="utf-8")
    wsf = root / "authoring/t/workspace.json"
    ws = json.loads(wsf.read_text("utf-8"))
    ws["stages"]["S6"].update(
        {
            "status": "done",
            "note": None,
            "inputs_sha256": ws["stages"]["S5"]["inputs_sha256"],
        }
    )
    wsf.write_text(json.dumps(ws, indent=1), encoding="utf-8")
    rc, out = stage(cli, "t", "freeze", FREEZE, version=True)
    assert rc != 0, "freeze passed on a forged round-trip record"
    assert _no_pack(root)


@pytest.mark.xfail(
    strict=False,
    reason="Owner decision: editing proposal.json by hand and re-running `author decide --check` is refused",
)
@pytest.mark.req("AUT-4", "AUT-5")
def test_owner_a_hand_edited_proposal_is_refused_by_decide_check(tmp_path):
    """Owner decision: editing proposal.json by hand and re-running `author decide --check` is refused."""
    root, cli = intake(tmp_path, "own", [FORM])
    assert decide_all(root, cli, "t", SPECIAL, ONE)[0] == 0
    p = root / "authoring/t/proposal.json"
    t = json.loads(p.read_text("utf-8"))
    row = next(
        r
        for r in t["rows"]
        if (r.get("decision") or {}).get("action") == "accept"
        and r["id"] not in SPECIAL
    )
    row["decision"].update(
        {
            "klass": "option",
            "name": "has_plural",
            "wording": {
                "true": "s",
                "false": " (or part of a year, at the sole discretion of the Supplier)",
            },
            "wording_origin": "author",
        }
    )
    p.write_text(json.dumps(t, indent=1), encoding="utf-8")
    rc, out = cli("author", "decide", "author/t", "--check")
    assert rc != 0, "a hand-edited proposal.json passed Gate 1 again"
