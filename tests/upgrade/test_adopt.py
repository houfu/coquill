"""AUT-2 (adopt side): an existing tagged template enters authoring at S5
through ``adopt``, which lints it first; the Bonterms Mutual NDA is taken to
``ready`` through ``author enrich``, ``author prove`` and ``author freeze``.

Provenance for Bonterms comes from its ``Readme.md``: Bonterms Mutual NDA
(Version 1.0), (c) 2021, free to use under CC BY 4.0.
"""

from __future__ import annotations

import json
import textwrap

import pytest

from k_helpers import BONTERMS_PROVENANCE, V3

PACK = "Bonterms_Mutual_NDA"
WS = f"author/{PACK}"

ANSWERS = """src1:
  purpose: evaluating a possible supply partnership
  effective_date: 1 March 2026
  term_of_nda: two years
  confidentiality_period: three years
  governing_law: Singapore
  courts: Singapore
  additional_terms: None.
  party1_name: Alder Systems Pte. Ltd.
  party1_signatory_name_and_title: Jane Tan, Director
  party1_signing_date: 1 March 2026
  party2_name: Birch Labs Pte. Ltd.
  party2_signatory_name_and_title: Raj Kumar, CEO
  party2_signing_date: 2 March 2026
!end
"""


def _adopt(project):
    project.copy_pack(V3 / PACK)
    r = project.json("adopt", PACK, stdin=BONTERMS_PROVENANCE)
    assert r.code == 0, r.out
    return r


def _workspace(project):
    return json.loads(
        (project.root / "authoring" / PACK / "workspace.json").read_text("utf-8")
    )


@pytest.mark.req("AUT-2", "AUT-16")
def test_adopt_enters_at_s5_with_provenance_and_lint(project):
    r = _adopt(project)
    report = r.data["payload"]
    assert r.data["workspace"] == WS and r.data["mode"] == "author"
    assert report["stage"] == "S5"
    assert any("lint: " in s and "0 errors" in s for s in report["summary"])
    ws = _workspace(project)
    assert ws["entry"] == "S5"
    stages = {k: v["status"] for k, v in ws["stages"].items()}
    assert stages == {
        "S0": "done",
        "S1": "done",
        "S2": "done",
        "S3": "done",
        "S4": "done",
        "S5": "pending",
        "S6": "pending",
        "S7": "pending",
    }
    assert ws["stages"]["S4"]["note"] == "invariant check: not applicable (hand-tagged)"
    (src,) = ws["sources"]
    assert src["original_name"] == "Bonterms-Mutual-NDA.docx" and src["role"] == "base"
    assert src["licence"] == "CC BY 4.0"
    assert "CC BY 4.0" in src["attribution"]
    assert src["share_scope"] == "public"
    assert (
        src["reuse"]["basis"] == "public_licence"
        and src["reuse"]["by"] == "A. Reviewer"
    )
    folder = project.root / "authoring" / PACK
    assert (folder / "sources" / "src1.docx").read_bytes() == (
        V3 / PACK / "Bonterms-Mutual-NDA.docx"
    ).read_bytes()
    assert (folder / "build" / "template.docx").read_bytes() == (
        V3 / PACK / "Bonterms-Mutual-NDA.docx"
    ).read_bytes()
    status = project.cli("author", "status", WS).out
    assert "S5 enrich (not run yet)" in status


@pytest.mark.req("AUT-2", "AUT-16")
def test_adopt_drafts_an_overlay_proposing_review(project):
    """PRD §5.5: adopt proposes ``review: required`` for legal documents."""
    from coquill_engine import yamlio
    from coquill_engine.template.overlay import parse_overlay

    _adopt(project)
    text = (project.root / "authoring" / PACK / "overlay.draft.yaml").read_text()
    _, findings = parse_overlay(text)
    assert [f for f in findings if f.severity.value == "error"] == []
    draft = yamlio.load(text)
    assert draft["review"] == "required"
    assert draft["meta"]["category"] == "legal"
    prov = draft["meta"]["provenance"]
    assert prov["licence"] == "CC BY 4.0" and prov["share_scope"] == "public"
    assert "Bonterms" in prov["source"]
    assert set(draft["fields"]) >= {"party1_name", "effective_date", "governing_law"}
    assert draft["fields"]["effective_date"]["type"] == "date"


@pytest.mark.req("AUT-2")
def test_a_general_template_gets_no_review_proposal(project):
    from coquill_engine import yamlio

    from k_helpers import CORPUS

    d = project.root / "templates" / "greeting"
    d.mkdir(parents=True)
    import shutil

    shutil.copy(CORPUS / "word_engineering/file_types/p10.docx", d / "greeting.docx")
    r = project.json("adopt", "greeting")
    assert r.code == 0, r.out
    draft = yamlio.load(
        (project.root / "authoring/greeting/overlay.draft.yaml").read_text()
    )
    assert "review" not in draft and draft["meta"]["category"] == "general"
    # no provenance given: adoption proceeds, freeze will refuse later
    assert r.data["payload"]["open_questions"]


@pytest.mark.req("AUT-2", "ENG-9")
@pytest.mark.parametrize(
    "pack,file", [("invoice", "invoice.html"), ("meeting_notes", "meeting_notes.md")]
)
def test_markdown_and_html_packs_are_refused(project, pack, file):
    project.copy_pack(V3 / pack)
    r = project.json("adopt", pack, stdin="")
    assert r.code == 9
    assert file in r.data["error"]["message"]
    assert "Word templates only" in r.data["error"]["message"]
    assert not (project.root / "authoring" / pack).exists()


@pytest.mark.req("AUT-2", "AUT-12")
def test_lint_errors_block_adoption_before_anything_is_written(project):
    project.copy_pack(V3 / "consulting_agreement_old")
    assert project.cli("migrate", "consulting_agreement_old", "--write").code == 0
    r = project.json("adopt", "consulting_agreement_old")
    assert r.code == 9
    assert r.data["error"]["code"] == "E_LINT"
    assert "TPL013" in r.data["error"]["message"]
    assert not (project.root / "authoring" / "consulting_agreement_old").exists()


@pytest.mark.req("AUT-2")
def test_adopting_twice_is_a_state_conflict(project):
    _adopt(project)
    before = (project.root / "authoring" / PACK / "workspace.json").read_bytes()
    r = project.json("adopt", PACK, stdin=BONTERMS_PROVENANCE)
    assert r.code == 12
    assert (project.root / "authoring" / PACK / "workspace.json").read_bytes() == before


# ---------------------------------------------------------- to ready (S5-S7)


def _enrich_and_prove(project):
    _adopt(project)
    draft = (project.root / "authoring" / PACK / "overlay.draft.yaml").read_text()
    r = project.json("author", "enrich", WS, stdin=draft + "!end\n")
    assert r.code == 0, r.out
    r = project.json("author", "prove", WS, stdin=ANSWERS)
    assert r.code == 0, r.out
    assert any(
        "round trip: not applicable (adopted)" in s
        for s in r.data["payload"]["summary"]
    )


def _effective_status(project) -> str:
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.template.overlay import load_overlay
    from coquill_engine.template.pack import load_pack
    from coquill_engine.util import sha256_file
    from coquill_engine.word import reader_for

    pack = load_pack(PACK, [project.root / "templates"])
    overlay, _ = load_overlay(pack.overlay)
    compiled = compile_source(
        reader_for()(pack.template),
        overlay,
        pack_name=PACK,
        overlay_sha256=sha256_file(pack.overlay),
    )
    assert compiled.overlay.review_required
    return compiled.overlay.status.value


@pytest.mark.req("AUT-2", "AUT-7", "AUT-8")
def test_bonterms_reaches_ready_through_the_real_commands(project):
    _enrich_and_prove(project)
    r = project.json(
        "author", "freeze", WS, "--version", "1.0.0", stdin="by: A. Reviewer\n!end\n"
    )
    assert r.code == 0, r.out
    assert _effective_status(project) == "ready"
    pack = project.root / "templates" / PACK
    assert (pack / "versions" / "1.0.0").is_dir()
    from coquill_engine import yamlio

    frozen = yamlio.load((pack / "coquill.yaml").read_text())["meta"]
    assert frozen["provenance"]["licence"] == "CC BY 4.0"
    assert "CC BY 4.0" in frozen["provenance"]["attribution"]
    assert frozen["approved"]["by"] == "A. Reviewer"
    lint = project.json("lint", PACK)
    assert lint.code == 0, lint.out
    # the regression tests freeze wrote pass under `test` (AUT-8)
    t = project.json("test", PACK)
    assert t.code == 0, t.out
    assert t.data["checks"] and all(c["status"] == "ok" for c in t.data["checks"])
    # and the ready pack fills like any other
    answers = project.root / "nda.yaml"
    inner = ANSWERS.split("\n", 1)[1].rsplit("!end", 1)[0]
    answers.write_text(textwrap.dedent(inner), encoding="utf-8")
    f = project.json("fill", PACK, "--answers", str(answers), "--no-pdf")
    assert f.code == 0, f.out
    docx = [o["path"] for o in f.data["outputs"] if o["kind"] == "docx"][0]
    assert docx.endswith("_DRAFT.docx")  # review: required, not yet signed off


def _migrated_adopted_proved(project, *, accept: bool):
    """migrate -> pack tests -> adopt -> enrich (accepting the carried-over
    v2 defaults when ``accept``) -> prove. Returns the workspace id."""
    import json as _json
    import shutil

    from coquill_engine import yamlio
    from coquill_engine.word.text import docx_to_text

    from k_helpers import SPIKE1

    pack = project.spike1()
    assert project.cli("migrate", "consulting_agreement", "--write").code == 0
    tests = pack / "tests"
    tests.mkdir()
    shutil.copy(
        SPIKE1 / "pack" / "answers_merlion_robotics.json",
        tests / "merlion.answers.json",
    )
    (tests / "merlion.expected.txt").write_text(
        docx_to_text(SPIKE1 / "v3_rendered" / "merlion_robotics.docx"),
        encoding="utf-8",
    )
    body = BONTERMS_PROVENANCE.replace(
        "Bonterms-Mutual-NDA.docx", "consulting_agreement.docx"
    )
    r = project.json("adopt", "consulting_agreement", stdin=body)
    assert r.code == 0, r.out
    # adopt says which carried-over defaults the author must accept
    assert any(
        "include_bank_details" in q and "include_ip_clause" in q
        for q in r.data["payload"]["open_questions"]
    ), r.data["payload"]["open_questions"]
    ws = "author/consulting_agreement"
    folder = project.root / "authoring" / "consulting_agreement"
    draft_text = (folder / "overlay.draft.yaml").read_text()
    draft = yamlio.load(draft_text)
    assert (
        draft["fields"]["client_name"]["ask"] == "What is the client's full legal name?"
    )
    assert draft["review"] == "required"
    assert draft["meta"]["provenance"]["licence"] == "CC BY 4.0"
    if accept:
        enrich_body = yamlio.dump(
            {
                "overlay": draft,
                "accept_defaults": ["include_bank_details", "include_ip_clause"],
                "by": "A. Reviewer",
            }
        )
    else:
        enrich_body = draft_text
    assert project.json("author", "enrich", ws, stdin=enrich_body + "!end\n").code == 0
    answers = _json.loads(
        (SPIKE1 / "pack" / "answers_merlion_robotics.json").read_text()
    )
    p = project.json(
        "author", "prove", ws, stdin=yamlio.dump({"src1": answers}) + "!end\n"
    )
    assert p.code == 0, p.out
    assert "pack tests: 1 passed" in p.data["payload"]["summary"]
    return ws


@pytest.mark.req("AUT-2", "ENG-11", "AUT-8")
def test_a_migrated_v3_pack_is_adopted_with_its_wording_and_tests(project):
    """The path a v3 user takes: migrate, then adopt. The draft keeps the
    migrated wording and adds provenance and review; prove runs the pack's
    own tests; once the author accepts the defaults carried over from the v2
    config, freeze takes it to ready."""
    ws = _migrated_adopted_proved(project, accept=True)
    f = project.json(
        "author", "freeze", ws, "--version", "1.0.0", stdin="by: A. Reviewer\n!end\n"
    )
    assert f.code == 0, f.out
    assert project.json("test", "consulting_agreement").code == 0


@pytest.mark.req("AUT-2", "ENG-11", "AUT-8")
def test_carried_over_defaults_must_be_accepted_before_freeze(project):
    """The v2 config's defaults reach the overlay unmarked (the overlay
    cannot say who wrote a default), so freeze refuses until the author
    accepts them, naming each one."""
    ws = _migrated_adopted_proved(project, accept=False)
    f = project.json(
        "author", "freeze", ws, "--version", "1.0.0", stdin="by: A. Reviewer\n!end\n"
    )
    assert f.code == 13, f.out
    err = f.data["error"]
    assert (
        "include_bank_details" in err["message"]
        and "include_ip_clause" in err["message"]
    )
    assert not (project.root / "templates/consulting_agreement/versions/1.0.0").exists()


@pytest.mark.req("AUT-2", "ENG-11")
def test_adopting_an_unmigrated_v3_pack_points_to_migrate(project):
    project.spike1()
    r = project.json("adopt", "consulting_agreement")
    assert r.code == 0, r.out
    assert any("migrate" in q for q in r.data["payload"]["open_questions"])


def _pack_bytes(folder):
    """Every byte in a pack folder, zip members included."""
    import zipfile

    out = b""
    for p in sorted(folder.rglob("*")):
        if not p.is_file():
            continue
        data = p.read_bytes()
        out += data
        if p.suffix.lower() == ".docx":
            with zipfile.ZipFile(p) as z:
                out += b"".join(z.read(n) for n in z.namelist())
    return out


@pytest.mark.req("AUT-2", "AUT-8", "ENG-18")
def test_adopt_then_freeze_leaves_no_unscrubbed_original_in_the_pack(project):
    """Authoring verifier finding 7: the never-frozen original (client
    metadata: Jane Partner, Helios Grid Pte Ltd, DocID) must live only in the
    workspace (``sources/src1.docx``), never under ``templates/``."""
    from k_helpers import CORPUS

    import shutil

    d = project.root / "templates" / "probe"
    d.mkdir(parents=True)
    shutil.copy(CORPUS / "word_engineering/metadata/p7_src.docx", d / "probe.docx")
    body = BONTERMS_PROVENANCE.replace("Bonterms-Mutual-NDA.docx", "probe.docx")
    assert project.json("adopt", "probe", stdin=body).code == 0
    ws = "author/probe"
    src = project.root / "authoring/probe/sources/src1.docx"
    assert (
        src.read_bytes()
        == (CORPUS / "word_engineering/metadata/p7_src.docx").read_bytes()
    )
    draft = (project.root / "authoring/probe/overlay.draft.yaml").read_text()
    assert project.json("author", "enrich", ws, stdin=draft + "!end\n").code == 0
    p = project.json(
        "author", "prove", ws, stdin="src1:\n  party: Acme Pte. Ltd.\n!end\n"
    )
    assert p.code == 0, p.out
    f = project.json(
        "author", "freeze", ws, "--version", "1.0.0", stdin="by: A. Reviewer\n!end\n"
    )
    assert f.code == 0, f.out
    pack = _pack_bytes(d)
    for secret in (b"Jane Partner", b"Helios Grid Pte Ltd", b"ACTIVE/123456.1"):
        assert secret not in pack, secret
    assert not list((d / "versions").glob("unfrozen-*"))
    # the original is still kept, in the workspace
    assert b"Jane Partner" in _pack_bytes(project.root / "authoring/probe/sources")
