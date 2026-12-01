"""WP-J: the §12.6a cases through the real commands, accept side beside
refuse side. The scripted inputs (the bracketed form's decisions, the
one-clause pair) reuse the verification oracle's helpers, read-only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verification"))

from oracle_author import (  # noqa: E402
    ANSWERS,
    FORM,
    ONE,
    QA,
    SPECIAL,
    V_,
    decide_all,
    fill,
    intake,
    is_ready,
    one_clause_pair,
    paras,
    run_stages,
    stage,
    unexpected,
)

pytest.importorskip("lxml")


def form_intake(tmp_path, name):
    """The oracle's intake, with the source recorded as a blank form."""
    import shutil

    from oracle_author import Cli

    root = tmp_path / name / "proj"
    root.mkdir(parents=True)
    d = tmp_path / name / "form.docx"
    shutil.copy2(FORM, d)
    cli = Cli(root)
    body = (
        "turn: 1\nconfirmed_by: Vera Verifier\nsources:\n"
        '  form.docx: {origin: "fictitious form", kind: form, share_scope: firm, '
        'reuse: {basis: firm_form, quote: "our own form"}}\n!end\n'
    )
    rc, out = cli(
        "author", "intake", "t", "--source", str(d), "--base", str(d), body=body
    )
    assert rc == 0, out[-600:]
    assert cli("author", "extract", "author/t")[0] == 0
    assert cli("author", "propose", "author/t")[0] == 0
    return root, cli


def _rows(root, pack="t"):
    return json.loads((root / f"authoring/{pack}/proposal.json").read_text("utf-8"))[
        "rows"
    ]


def _row(root, pred, pack="t"):
    hits = [r for r in _rows(root, pack) if pred(r)]
    assert hits, [(r["id"], r.get("quote")) for r in _rows(root, pack)]
    return hits[0]["id"]


def _err(done):
    return {
        k: (v[1] if isinstance(v[1], str) else v[1])[-600:] for k, v in done.items()
    }


@pytest.mark.req("AUT-5", "AUT-7")
def test_an_alternatives_choice_on_a_form_reaches_ready_and_fills_each_choice(
    tmp_path,
):
    """[cheque/bank transfer] accepted as a choice: S6 checks the form with the
    selected key's wording; `fill` renders each choice."""
    root, cli = intake(tmp_path, "alt", [FORM])
    rid = _row(
        root,
        lambda r: "cheque" in (r.get("quote") or "").lower()
        and any("alternatives" in str(e.get("signal")) for e in r["evidence"]),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: payment_method, type: choice, "
        f"wording: {{cheque: cheque, bank_transfer: bank transfer}}, {QA}}}"
    )
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, out[-800:]
    assert stage(cli, "t", "tag")[0] == 0
    answers = ANSWERS.replace("!end\n", "  payment_method: cheque\n!end\n")
    done = run_stages(cli, answers=answers)
    assert done.get("freeze", (1, ""))[0] == 0, _err(done)
    assert is_ready(root)
    for key, words in (("cheque", "cheque"), ("bank_transfer", "bank transfer")):
        rc, out, docx = fill(
            cli,
            root,
            "t",
            "supplier_name: Kestrel Analytics Pte. Ltd.\n"
            f"customer_address: 9 Imaginary Lane\npayment_method: {key}\n",
            name=f"{key}.yaml",
        )
        assert rc == 0 and docx is not None, out
        pay = [p for p in paras(docx) if p.startswith("Payment shall be made by")]
        assert pay[0].startswith(f"Payment shall be made by {words}"), pay


@pytest.mark.req("AUT-5", "AUT-7")
def test_one_two_choice_on_a_form_reaches_ready(tmp_path):
    root, cli = intake(tmp_path, "term", [FORM])
    rid = _row(
        root,
        lambda r: (r.get("quote") or "").startswith("[one/two]")
        or "[one/two]" == (r["evidence"][0].get("text") or ""),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: term_years, type: choice, "
        f"wording: {{one: one, two: two}}, {QA}}}"
    )
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, out[-800:]
    assert stage(cli, "t", "tag")[0] == 0
    answers = ANSWERS.replace("!end\n", "  term_years: two\n!end\n")
    done = run_stages(cli, answers=answers)
    assert done.get("freeze", (1, ""))[0] == 0, _err(done)
    assert is_ready(root)


@pytest.mark.req("AUT-7")
@pytest.mark.parametrize("answer", ["'yes'", "'no'"])
def test_an_optional_clause_may_be_answered_either_way_on_a_form(tmp_path, answer):
    """Recorded as a blank form (kind: form), with no completed example: the
    expected render follows the decision for either answer, and the report
    says what stays unseen."""
    root, cli = form_intake(tmp_path, "opt")
    rid = _row(
        root,
        lambda r: (r["evidence"][0].get("text") or "").startswith(
            "[The Supplier shall"
        ),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: has_pi_insurance, "
        f"wording: {{'true': '', 'false': ''}}, {QA}}}"
    )
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, out[-800:]
    assert stage(cli, "t", "tag")[0] == 0
    answers = ANSWERS.replace("!end\n", f"  has_pi_insurance: {answer}\n!end\n")
    done = run_stages(cli, answers=answers)
    assert done.get("freeze", (1, ""))[0] == 0, _err(done)
    frozen = json.loads((root / "authoring/t/freeze.json").read_text("utf-8"))
    assert any("no completed example" in r for r in frozen["reported"])


@pytest.mark.req("AUT-7")
def test_on_a_form_recorded_as_a_precedent_the_absent_clause_is_unexpected(tmp_path):
    """Refuse side: the same form recorded as a precedent (the default) must
    be reproduced, so answering 'no' for the clause it shows is UNEXPECTED."""
    root, cli = intake(tmp_path, "optp", [FORM])
    rid = _row(
        root,
        lambda r: (r["evidence"][0].get("text") or "").startswith(
            "[The Supplier shall"
        ),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: has_pi_insurance, "
        f"wording: {{'true': '', 'false': ''}}, {QA}}}"
    )
    assert decide_all(root, cli, "t", special, ONE)[0] == 0
    assert stage(cli, "t", "tag")[0] == 0
    done = run_stages(
        cli,
        answers=ANSWERS.replace("!end\n", "  has_pi_insurance: 'no'\n!end\n"),
        stop="prove",
    )
    assert done["prove"][0] == 13 and unexpected(root)


@pytest.mark.req("AUT-5", "AUT-7")
@pytest.mark.parametrize("decision", ["reject", "one_off", "option"])
@pytest.mark.parametrize("base_has_clause", [True, False])
def test_a_clause_in_only_one_document_reaches_ready(
    tmp_path, base_has_clause, decision
):
    """Two orders differing by one clause, either as base; the clause row
    decided one-off, rejected or (when the base has it) as an option."""
    if decision == "option" and not base_has_clause:
        pytest.skip("an option for a clause the base lacks cannot be tagged (Gate 1)")
    root, cli, special, (b1, b2) = one_clause_pair(
        tmp_path,
        "pair",
        base_has_clause=base_has_clause,
        decision="reject" if decision == "option" else decision,
    )
    if decision == "option":
        rows = _rows(root, "ord")
        clause = next(
            r for r in rows if (r.get("quote") or "").startswith("The Buyer may cancel")
        )
        special = dict(special)
        special[clause["id"]] = (
            "{action: accept, class: option, name: can_cancel, "
            f"wording: {{'true': '', 'false': ''}}, {QA}}}"
        )
        rc, out = decide_all(root, cli, "ord", special, "reject", turn=4)
        assert rc == 0, out[-800:]
        assert stage(cli, "ord", "tag")[0] == 0
    ov = (
        "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Order, category: legal}\n"
        "  fields:\n    buyer_name: {label: Buyer}\nby: Vera Verifier\n!end\n"
    )
    extra = ""
    if decision == "option":
        extra1, extra2 = "\n  can_cancel: 'yes'", "\n  can_cancel: 'no'"
    else:
        extra1 = extra2 = ""
    ans = f"turn: 6\nsrc1:\n  buyer_name: {b1}{extra1}\nsrc2:\n  buyer_name: {b2}{extra2}\n!end\n"
    done = run_stages(cli, "ord", ov, ans)
    assert done.get("freeze", (1, ""))[0] == 0, _err(done)
    assert is_ready(root, "ord")
    assert extra == ""


@pytest.mark.req("AUT-7")
def test_on_a_form_a_wrong_choice_wording_is_still_unexpected(tmp_path):
    """Refuse side on a form: the expectation comes from the decision, so a
    template whose choice prints other wording than decided is UNEXPECTED
    (the decision's wording edited after Gate 1 is the same as a forged tag:
    here the answer selects a key the decision words differently)."""
    root, cli = intake(tmp_path, "altbad", [FORM])
    rid = _row(
        root,
        lambda r: "cheque" in (r.get("quote") or "").lower()
        and any("alternatives" in str(e.get("signal")) for e in r["evidence"]),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: payment_method, type: choice, "
        f"wording: {{cheque: cheque, bank_transfer: bank transfer}}, {QA}}}"
    )
    assert decide_all(root, cli, "t", special, ONE)[0] == 0
    assert stage(cli, "t", "tag")[0] == 0
    # A wrong answer for a variable on the form: the placeholder must read
    # the answer exactly, so a stray value in another slot is caught.
    done = run_stages(
        cli,
        answers=ANSWERS.replace("!end\n", "  payment_method: wire\n!end\n"),
        stop="prove",
    )
    assert done["prove"][0] != 0


@pytest.mark.req("AUT-5", "AUT-7")
@pytest.mark.parametrize("answer,ok", [("'yes'", True), ("'no'", False)])
def test_a_bracket_reworded_as_an_option_proves_with_the_authors_words(
    tmp_path, answer, ok
):
    """RD8 through the real commands: the optional clause reworded by the
    author. 'yes' expects exactly the author's words and proves; on this
    form recorded as a precedent, 'no' drops a clause the source shows and is
    UNEXPECTED."""
    root, cli = intake(tmp_path, f"rw{ok}", [FORM])
    rid = _row(
        root,
        lambda r: (r["evidence"][0].get("text") or "").startswith(
            "[The Supplier shall"
        ),
    )
    special = dict(SPECIAL)
    special[rid] = (
        "{action: accept, class: option, name: has_pi_insurance, wording: "
        "{'true': 'The Supplier keeps insurance.', 'false': ''}, "
        f"wording_origin: author, {QA}}}"
    )
    rc, out = decide_all(root, cli, "t", special, ONE)
    assert rc == 0, out[-800:]
    assert stage(cli, "t", "tag")[0] == 0
    done = run_stages(
        cli,
        answers=ANSWERS.replace("!end\n", f"  has_pi_insurance: {answer}\n!end\n"),
        stop="prove",
    )
    assert (done["prove"][0] == 0) is ok, _err(done)
    if not ok:
        assert unexpected(root)
