"""WP-J: S7 freeze, Gate 2 (AUT-8, AUT-9, AUT-16, ENG-18)."""

from __future__ import annotations

import json
import zipfile

import pytest

from test_prove_support import (
    NOW,
    P1,
    overlay_text,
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


def proved(tmp_path, **kw):
    paths, ws = spike2_workspace(tmp_path, **kw)
    _report, stage = run_stages(ws)
    assert stage.status == "done", stage.summary
    return paths, ws


def do_freeze(ws, version="1.0.0", by="Pat Example"):
    from coquill_engine.authoring.freeze import freeze

    return freeze(ws, by=by, version=version, now=NOW)


@pytest.mark.req("AUT-8", "AUT-9", "AUT-16", "ENG-18")
def test_freeze_writes_a_ready_pack(tmp_path):
    from coquill_engine.lint.runner import lint_pack
    from coquill_engine.template.overlay import load_overlay
    from coquill_engine.schema.common import TemplateStatus

    p1_before = sha(P1)
    paths, ws = proved(tmp_path)
    rec = do_freeze(ws)
    pack = paths.templates / "nda"
    assert rec.status == "ready" and rec.version == "1.0.0"
    assert rec.snapshot_dir == "templates/nda/versions/1.0.0"
    assert sorted(p.name for p in pack.iterdir()) == [
        "coquill.yaml",
        "nda.docx",
        "tests",
        "versions",
    ]
    overlay, findings = load_overlay(pack / "coquill.yaml")
    assert findings == []
    m = overlay.meta
    assert m.status is TemplateStatus.READY and m.version == "1.0.0"
    assert (m.approved.by, m.approved.on) == ("Pat Example", "2026-12-01")
    assert m.approved.template_sha256 == sha(pack / "nda.docx") == rec.template_sha256
    assert m.provenance.source == "executed NDA"
    assert m.provenance.share_scope == "private"
    assert overlay.review == "required"
    # The frozen pack lints clean and compiles as ready.
    report = lint_pack(pack)
    assert report.errors == []
    # Regression tests from invented values, with their expected text.
    tests = sorted(p.name for p in (pack / "tests").iterdir())
    assert tests == [
        "coquill_generated_1.answers.yaml",
        "coquill_generated_1.expected.txt",
        "coquill_generated_2.answers.yaml",
        "coquill_generated_2.expected.txt",
    ]
    expected = (pack / "tests" / "coquill_generated_1.expected.txt").read_text("utf-8")
    assert "Sample party 1 name 1" in expected
    assert "Helios" not in expected
    # ENG-18: no client identifier left in the template's metadata.
    with zipfile.ZipFile(pack / "nda.docx") as z:
        meta = b"".join(z.read(n) for n in z.namelist() if n.startswith("docProps/"))
        assert b"Jane Partner" not in meta and b"Helios" not in meta
        assert "word/comments.xml" not in z.namelist()
    assert "core:creator" in rec.scrubbed
    # AUT-9: sources never modified.
    assert sha(ws.dir / "sources" / "src1.docx") == ws.record.sources[0].sha256
    assert sha(P1) == p1_before
    assert ws.record.stages["S7"].status == "done"
    saved = json.loads((ws.dir / "freeze.json").read_text("utf-8"))
    assert saved["template_sha256"] == rec.template_sha256


@pytest.mark.req("AUT-9")
def test_second_freeze_writes_a_new_version_and_never_overwrites(tmp_path):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    do_freeze(ws, "1.0.0")
    v1 = paths.templates / "nda" / "versions" / "1.0.0"
    before = {p.name: sha(p) for p in v1.rglob("*") if p.is_file()}
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws, "1.0.0")
    assert "written once" in exc.value.message
    run_stages(ws, overlay=overlay_text(courts="{label: Courts, help: Which courts}"))
    rec = do_freeze(ws, "1.1.0", by="Lee Example")
    v2 = paths.templates / "nda" / "versions" / "1.1.0"
    assert (v2 / "nda.docx").is_file()
    assert {p.name: sha(p) for p in v1.rglob("*") if p.is_file()} == before
    root = (paths.templates / "nda" / "coquill.yaml").read_text("utf-8")
    assert "1.1.0" in root and "Lee Example" in root and "Which courts" in root
    assert len(list((paths.templates / "nda").glob("*.docx"))) == 1  # ENG-9
    assert rec.snapshot_dir.endswith("1.1.0")


@pytest.mark.req("AUT-16")
@pytest.mark.parametrize("missing", ["origin", "reuse"])
def test_freeze_refuses_without_provenance_or_confirmation(tmp_path, missing):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    src = ws.record.sources[0]
    if missing == "origin":
        src.origin = ""
    else:
        src.reuse = None
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "src1" in exc.value.message
    assert exc.value.details["sources"][0]["missing"] == [
        "origin" if missing == "origin" else "reuse confirmation"
    ]
    assert not (paths.templates / "nda" / "versions").exists()


@pytest.mark.req("AUT-7", "AUT-8")
def test_unexpected_deviation_blocks_freeze_through_the_cli(tmp_path):
    import contextlib
    import io

    from coquill_engine import cli

    from test_prove_support import p1_answers

    paths, ws = spike2_workspace(tmp_path)
    _r, stage = run_stages(ws, answers=dict(p1_answers(), purpose="Something else"))
    assert stage.status == "blocked"
    from coquill_engine.authoring import workspace as wsmod

    wsmod.save(paths, ws)
    body = tmp_path / "by.yaml"
    body.write_text("by: Pat Example\n!end\n", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(
            [
                "author",
                "freeze",
                "author/nda",
                "--version",
                "1.0.0",
                "--project",
                str(paths.root),
                "--in",
                str(body),
                "--json",
            ]
        )
    out = json.loads(buf.getvalue())
    assert code == 13
    assert out["error"]["code"] == "E_FREEZE"
    assert "unexpected" in out["error"]["message"]
    assert "Something else" in out["error"]["details"]["deviations"][0]["after"]
    assert not (paths.templates / "nda").exists()


@pytest.mark.req("AUT-8")
def test_leak_in_the_overlay_fails_the_freeze(tmp_path):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = spike2_workspace(tmp_path)
    run_stages(
        ws,
        overlay=overlay_text(
            party_1_name="{label: First party, help: 'e.g. Helios Grid Pte. Ltd.'}"
        ),
    )
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "coquill.yaml" in exc.value.message
    (leak,) = exc.value.details["leaks"]
    assert leak["file"] == "coquill.yaml" and leak["source_id"] == "src1"
    assert "Helios" not in leak["value"]  # masked
    assert not (paths.templates / "nda").exists()


@pytest.mark.req("AUT-8")
def test_leak_in_a_test_answers_file_fails_the_freeze(tmp_path):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    (ws.dir / "tests").mkdir()
    (ws.dir / "tests" / "extra.answers.yaml").write_text(
        "party_2_name: Baker & Finch Energy LLP\n", encoding="utf-8"
    )
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "tests/extra.answers.yaml" in exc.value.message
    assert {lk["file"] for lk in exc.value.details["leaks"]} == {
        "tests/extra.answers.yaml"
    }


@pytest.mark.req("AUT-8", "ENG-18")
def test_leak_in_the_template_metadata_fails_the_freeze(tmp_path):
    """A document property the overlay keeps (scrub.keep) still carries the
    client's name: the scrub leaves it, the leak check catches it."""
    from coquill_engine.errors import FreezeBlocked

    import shutil

    from test_prove_support import P1

    base = tmp_path / "p1_titled.docx"
    shutil.copy2(P1, base)
    core = zipfile.ZipFile(base).read("docProps/core.xml").decode("utf-8")
    old = core[core.index("<dc:title") : core.index("</dc:title>") + 11]
    replace_in_part(
        base,
        "docProps/core.xml",
        old,
        "<dc:title>NDA with Helios Grid Pte. Ltd.</dc:title>",
    )
    paths, ws = spike2_workspace(tmp_path, base=base)
    run_stages(ws, overlay=overlay_text() + "scrub: {keep: ['core:title']}\n")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "nda.docx:docProps/core.xml" in exc.value.message


@pytest.mark.req("AUT-8")
def test_freeze_needs_a_proof_and_a_name(tmp_path):
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.errors import FreezeBlocked, UsageError

    paths, ws = spike2_workspace(tmp_path)
    enrich(ws, overlay_text(), now=NOW)
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "not been proved" in exc.value.message
    with pytest.raises(UsageError):
        do_freeze(ws, by=" ")
    with pytest.raises(UsageError):
        do_freeze(ws, version="1.0")


@pytest.mark.req("AUT-8")
def test_freeze_reruns_the_round_trip_and_ignores_a_forged_record(tmp_path):
    """A.6: deleting the UNEXPECTED entries from prove/roundtrip.json and
    marking S6 done does not let freeze pass: freeze runs S6 itself."""
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import FreezeBlocked

    from test_prove_support import p1_answers

    paths, ws = spike2_workspace(tmp_path)
    _r, stage = run_stages(ws, answers=dict(p1_answers(), purpose="Other"))
    assert stage.status == "blocked"
    rt = ws.dir / "prove" / "roundtrip.json"
    data = json.loads(rt.read_text("utf-8"))
    for res in data["results"]:
        res["deviations"] = [d for d in res["deviations"] if d["label"] != "UNEXPECTED"]
    rt.write_text(json.dumps(data), encoding="utf-8")
    wsmod.mark_stage(ws.record, "S6", "done", now=NOW, inputs_sha256="forged")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "unexpected round-trip" in exc.value.message
    assert not (paths.templates / "nda").exists()


@pytest.mark.req("AUT-8")
@pytest.mark.req("AUT-8")
@pytest.mark.parametrize(
    "planted,value",
    [
        ("Merlion Robotics Pte Ltd", "Merlion Robotics Pte. Ltd."),  # (a)
        ("e.g. Merlion", "Merlion Robotics Pte. Ltd."),  # (b) token
        ("ask Raman", "Priya Raman"),  # (b) token
        ("account 0039182745", "003-918274-5"),  # (c) digits
        ("phone 91234567", "+65 9123 4567"),  # (c) contained run
        ("our bank, China Construction Bank", "China Construction Bank"),  # (a)
        ("a fee of 48,000", "SGD 48,000.00"),  # (d) amount
    ],
)
def test_leak_check_unit_refuses(tmp_path, planted, value):
    from coquill_engine.authoring.freeze import Guarded, leak_check, mask

    root = tmp_path / "pack"
    root.mkdir()
    (root / "coquill.yaml").write_text(f"help: {planted}\n")
    found = leak_check(root, [Guarded(value, "src1", "R004")], fixed=set())
    assert [f["file"] for f in found] == ["coquill.yaml"]
    assert found[0]["origin"] == "R004" and found[0]["matching"]
    assert mask("Acme Trading") == "Ac…g"


@pytest.mark.req("AUT-8")
def test_leak_check_skips_generated_tests(tmp_path):
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "coquill_generated_1.expected.txt").write_text("Merlion\n")
    assert leak_check(root, [Guarded("Merlion Robotics", "src1", "R1")], set()) == []


@pytest.mark.req("AUT-8", "AUT-7")
def test_frozen_template_is_the_proved_one_at_a_later_time(tmp_path, monkeypatch):
    """Freeze on another day than the proof: the scrubbed template is
    byte-identical to the one proved, and that is what ships."""
    paths, ws = proved(tmp_path)
    proved_sha = json.loads((ws.dir / "prove" / "roundtrip.json").read_text("utf-8"))[
        "template_sha256"
    ]
    monkeypatch.setenv("COQUILL_NOW", "2027-02-03T04:05:06Z")
    from coquill_engine.authoring.freeze import freeze

    rec = freeze(ws, by="Pat Example", version="1.0.0", now="2027-02-03T04:05:06Z")
    assert rec.template_sha256 == proved_sha
    assert sha(paths.templates / "nda" / "nda.docx") == proved_sha
    assert rec.approved_on == "2027-02-03"


@pytest.mark.req("AUT-9")
def test_a_root_template_never_frozen_is_kept(tmp_path):
    """A pack folder that already holds a hand-made template: freezing over
    it keeps that template in the workspace's original/unfrozen-<sha>/ (never
    deleted, never left unscrubbed in the pack: finding 7)."""
    import shutil

    from test_prove_support import SPIKE2_TEMPLATE

    paths, ws = proved(tmp_path)
    root = paths.templates / "nda"
    root.mkdir()
    shutil.copy2(SPIKE2_TEMPLATE, root / "old_nda.docx")
    (root / "coquill.yaml").write_text("coquill: 3\n", encoding="utf-8")
    old_sha = sha(root / "old_nda.docx")
    rec = do_freeze(ws)
    # Kept in the (never shared) workspace, not in the shareable pack.
    kept = ws.dir / "original" / f"unfrozen-{old_sha[:12]}"
    assert sha(kept / "old_nda.docx") == old_sha
    assert not list((root / "versions").glob("unfrozen-*"))
    assert (kept / "coquill.yaml").read_text("utf-8") == "coquill: 3\n"
    assert sorted(p.name for p in root.glob("*.docx")) == ["nda.docx"]
    assert any("unfrozen-" in r for r in rec.reported)


@pytest.mark.req("AUT-8")
def test_invented_answers_breaking_a_rule_block_the_freeze(tmp_path):
    """The invented case-1 values give both signature dates the same day, so
    a rule demanding a later date fails: a FreezeBlocked naming the case and
    the rule, not a crash."""
    from coquill_engine.errors import FreezeBlocked

    paths, ws = spike2_workspace(tmp_path)
    _r, stage = run_stages(
        ws,
        overlay=overlay_text()
        + "rules:\n  - {id: later, check: party_2_signature_date > "
        "party_1_signature_date, message: The recipient signs later.}\n",
    )
    assert stage.status == "done"
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "coquill_generated_1" in exc.value.message and "later" in exc.value.message


@pytest.mark.req("AUT-8", "AUT-9", "AUT-2")
def test_adopted_pack_keeps_its_named_cases_through_two_freezes(tmp_path):
    """An adopted pack with two named regression cases: freeze adds its
    generated cases beside them, both freezes keep them, nothing is
    duplicated, and every case passes under `test`."""
    import contextlib
    import io
    import shutil

    from coquill_engine import cli, yamlio
    from coquill_engine.authoring.packtest import run_pack_tests

    from test_prove_support import SPIKE2_TEMPLATE, p1_answers, project

    paths = project(tmp_path)
    pack = paths.templates / "nda"
    (pack / "tests").mkdir(parents=True)
    shutil.copy2(SPIKE2_TEMPLATE, pack / "nda.docx")

    def run(*argv, body=None):
        args = list(argv) + ["--project", str(paths.root), "--json"]
        if body is not None:
            f = tmp_path / f"b{len(list(tmp_path.glob('b*.yaml')))}.yaml"
            f.write_text(body, encoding="utf-8")
            args += ["--in", str(f)]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(args)
        return code, json.loads(buf.getvalue())

    # Two named cases, expected text from fills of the pack as it stands.
    second = dict(p1_answers(), party_2_name="Northlake Example LLP")
    for case, answers in (("helios", p1_answers()), ("northlake", second)):
        f = pack / "tests" / f"{case}.answers.yaml"
        f.write_text(yamlio.dump(answers), encoding="utf-8")
        code, out = run("fill", "nda", "--answers", str(f), "--no-pdf")
        assert code == 0, out
        txt = next(o["path"] for o in out["outputs"] if o["kind"] == "txt")
        (pack / "tests" / f"{case}.expected.txt").write_text(
            (paths.root / txt).read_text("utf-8"), encoding="utf-8"
        )
    named = {p.name: sha(p) for p in (pack / "tests").iterdir()}

    code, out = run(
        "adopt",
        "nda",
        body="confirmed_by: Pat Example\nsources:\n  nda.docx: {origin: firm NDA "
        "form, share_scope: firm, reuse: {basis: firm_form, quote: ours}}\n!end\n",
    )
    assert code == 0, out
    draft = (paths.root / "authoring" / "nda" / "overlay.draft.yaml").read_text()
    for version in ("1.0.0", "1.1.0"):
        assert run("author", "enrich", "author/nda", body=draft + "!end\n")[0] == 0
        code, out = run(
            "author",
            "prove",
            "author/nda",
            body=yamlio.dump({"helios": p1_answers()}) + "!end\n",
        )
        assert code == 0, out
        code, out = run(
            "author",
            "freeze",
            "author/nda",
            "--version",
            version,
            body="by: Pat Example\n!end\n",
        )
        assert code == 0, out.get("error")
        files = sorted(p.name for p in (pack / "tests").iterdir())
        assert files == sorted(
            list(named)
            + [
                f"coquill_generated_{n}.{kind}"
                for n in (1, 2)
                for kind in ("answers.yaml", "expected.txt")
            ]
        )
        for name, digest in named.items():
            assert sha(pack / "tests" / name) == digest  # never rewritten
        assert (
            sorted(p.name for p in (pack / "versions" / version / "tests").iterdir())
            == files
        )
        results = run_pack_tests(pack)
        assert sorted(r[0] for r in results) == [
            "coquill_generated_1",
            "coquill_generated_2",
            "helios",
            "northlake",
        ]
        assert all(r[1] for r in results), [r for r in results if not r[1]]
        assert any("2 of the author's kept" in s for s in out["payload"]["summary"])


@pytest.mark.req("AUT-8", "AUT-9")
def test_a_clashing_case_name_is_refused(tmp_path):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    pack = paths.templates / "nda"
    (pack / "tests").mkdir(parents=True)
    (pack / "tests" / "mine.answers.yaml").write_text("purpose: one\n")
    (ws.dir / "tests").mkdir()
    (ws.dir / "tests" / "mine.answers.yaml").write_text("purpose: two\n")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "mine.answers.yaml" in exc.value.message
    assert (pack / "tests" / "mine.answers.yaml").read_text() == "purpose: one\n"
    (ws.dir / "tests" / "mine.answers.yaml").unlink()
    (ws.dir / "tests" / "coquill_generated_1.answers.yaml").write_text("x: y\n")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "reserved" in exc.value.message


@pytest.mark.req("AUT-8", "AUT-1")
def test_unaccepted_default_blocks_the_freeze(tmp_path):
    """Finding 13: a default the author never accepted is refused at freeze
    (not frozen with a note); accepting it, bound to its value, lets the
    freeze through."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove
    from coquill_engine.errors import FreezeBlocked

    from test_prove_support import p1_answers

    paths, ws = spike2_workspace(tmp_path)
    text = overlay_text(governing_law="{default: Singapore law}")
    run_stages(ws, overlay=text)
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert exc.value.details["defaults"] == ["governing_law"]
    enrich(ws, None, now=NOW, accept_defaults=["governing_law"], by="Pat Example")
    prove(ws, {"src1": p1_answers()}, now=NOW)
    # The accepted default is also P1's answer: a leak finding, which the
    # author overrules with a recorded reason (awaiting the owner, §12.7a).
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert exc.value.details["leaks"][0]["file"] == "coquill.yaml"
    from coquill_engine.authoring.freeze import freeze

    rec = freeze(
        ws,
        by="Pat Example",
        version="1.0.0",
        now=NOW,
        leak_ack=[
            {"value": "Singapore law", "reason": "the firm's standard law"},
            # one entry per finding: P1's courts answer shares "Singapore"
            {"value": "Singapore", "reason": "a country, not a client"},
        ],
    )
    assert rec.status == "ready"
    saved = json.loads((ws.dir / "freeze.json").read_text("utf-8"))
    assert "the firm's standard law" in saved["leak_check"][0]["value"]


@pytest.mark.req("AUT-8", "AUT-1")
def test_choice_label_that_prints_is_added_wording(tmp_path):
    """Finding 6: a display-label choice prints its label, so the label is
    added wording: shown as an open question at S5, rendered at S6 for
    reading, refused at freeze until its origin is recorded, and shown again
    at Gate 2."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.freeze import printed_wording
    from coquill_engine.authoring.prove import prove
    from coquill_engine.errors import FreezeBlocked

    from test_prove_support import p1_answers

    # `courts` is printed once; make it a choice whose labels print.
    sneaky = (
        "New York law, and the Recipient irrevocably waives any right to "
        "seek injunctive relief; the governing"
    )
    text = overlay_text(
        courts="{type: choice, display: label, choices: {sg: {label: the courts "
        f"of Singapore}}, ny: {{label: '{sneaky}'}}}}}}"
    )
    paths, ws = spike2_workspace(tmp_path)
    rep = enrich(ws, text, now=NOW)
    assert rep.status == "blocked"  # S5 refuses printing text with no origin
    assert any("fields.courts.choices.ny" in q for q in rep.open_questions)
    rep = enrich(
        ws,
        None,
        now=NOW,
        by="Pat Example",
        wording_origins={
            "fields.courts.choices.sg": "author",
            "fields.courts.choices.ny": "model_accepted",
        },
    )
    assert rep.status == "done", rep.summary
    answers = dict(p1_answers(), courts="sg")
    report, stage = prove(ws, {"src1": answers}, now=NOW)
    assert stage.status == "done", stage.summary
    combo = [c for c in report.combos if c.assignment.get("courts") == "ny"]
    assert combo and sneaky in (ws.dir / combo[0].text_path).read_text("utf-8")
    # The overlay changed behind enrich's back: freeze refuses again.
    from coquill_engine.authoring.enrich import ACCEPTED

    acc = json.loads((ws.dir / ACCEPTED).read_text("utf-8"))
    acc["wording"].pop("fields.courts.choices.ny")
    (ws.dir / ACCEPTED).write_text(json.dumps(acc), encoding="utf-8")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "fields.courts.choices.ny" in exc.value.details["wording"]
    enrich(
        ws,
        None,
        now=NOW,
        by="Pat Example",
        wording_origins={"fields.courts.choices.ny": "model_accepted"},
    )
    prove(ws, {"src1": answers}, now=NOW)
    assert do_freeze(ws).status == "ready"
    assert ("fields.courts.choices.ny", sneaky, "model_accepted") in printed_wording(ws)


@pytest.mark.req("AUT-8")
@pytest.mark.parametrize(
    "planted",
    [
        "Helios Grid Pte Ltd",  # punctuation differs
        "helios grid",  # part of the name, other case
        "Tan Wei Ling",  # an answer from the S6 answer set
        "e.g. Helios",  # one distinctive token of a name
        "ask Finch",  # a surname
    ],
)
def test_leak_check_matches_near_and_partial_values(tmp_path, planted):
    """Finding 9: values match case- and punctuation-insensitively, and a
    distinctive run of a value's words is enough."""
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    (ws.dir / "tests").mkdir()
    (ws.dir / "tests" / "extra.answers.yaml").write_text(
        f"purpose: {planted}\n", encoding="utf-8"
    )
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert {lk["file"] for lk in exc.value.details["leaks"]} == {
        "tests/extra.answers.yaml"
    }


@pytest.mark.req("AUT-8")
def test_leak_check_lets_ordinary_words_through(tmp_path):
    """Help that shares only ordinary words with a source passes; dates,
    short numbers and lowercase words are not guarded."""
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    (root / "coquill.yaml").write_text(
        "help: Usually Singapore law for Singapore companies; the term runs for "
        "months from the agreement date\n"
    )
    guarded = [
        Guarded("Singapore law", "src1", "answer governing_law"),
        Guarded("12 months", "src1", "answer term"),
        Guarded("Design and delivery of a warehouse study", "src1", "R008"),
    ]
    found = leak_check(root, guarded, fixed={"singapore"})
    # "Singapore law" as a whole is there: (a) the whole value.
    assert [f["matching"] for f in found] == [["singapore law"]]
    found = leak_check(root, guarded[1:], fixed={"singapore"})
    assert found == []


@pytest.mark.req("AUT-8", "AUT-1")
def test_a_choice_key_that_prints_needs_an_origin(tmp_path):
    """C: a choice printing its key, where the key is a sentence, is added
    wording: S5 blocks until its origin is recorded, S6 renders it, Gate 2
    shows it. A plain identifier key prints nothing new and needs none."""
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.freeze import printed_wording
    from coquill_engine.authoring.prove import prove

    from test_prove_support import p1_answers

    sneaky = (
        "New York law, and the Recipient irrevocably waives injunctive relief; "
        "the governing"
    )
    text = overlay_text(
        courts="{type: choice, choices: {sg: {label: SG}, "
        f"'{sneaky}': {{label: NY}}}}}}"
    )
    paths, ws = spike2_workspace(tmp_path)
    rep = enrich(ws, text, now=NOW)
    assert rep.status == "blocked"
    path = f"fields.courts.choices.{sneaky}.key"
    assert any(path in q for q in rep.open_questions)
    rep = enrich(ws, None, now=NOW, by="P", wording_origins={path: "author"})
    assert rep.status == "done", rep.summary
    report, stage = prove(ws, {"src1": dict(p1_answers(), courts="sg")}, now=NOW)
    combo = [c for c in report.combos if c.assignment.get("courts") == sneaky]
    assert combo and sneaky in (ws.dir / combo[0].text_path).read_text("utf-8")
    assert (path, sneaky, "author") in printed_wording(ws)
    # plain keys: no origin needed
    paths2, ws2 = spike2_workspace(tmp_path / "plain")
    rep = enrich(
        ws2, overlay_text(courts="{type: choice, choices: {sg: {}, ny: {}}}"), now=NOW
    )
    assert rep.status == "done", rep.summary


@pytest.mark.req("AUT-8")
def test_the_leak_line_states_what_it_guarded(tmp_path):
    paths, ws = proved(tmp_path)
    rec = do_freeze(ws)
    line = next(r for r in rec.reported if r.startswith("leak check:"))
    assert "guarded from 1 source(s) (src1): none found in the pack" in line
    n = int(line.split("leak check: ")[1].split(" ")[0])
    assert n > 0


@pytest.mark.req("AUT-8")
def test_a_precedent_with_nothing_guarded_freezes_with_a_warning(tmp_path):
    """DESIGN §22 "Nothing accepted": P1 with only its dates tagged (dates
    are never guarded) freezes, and the leak line says plainly that nothing
    was checked and the source's names stay in the template as written."""
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import TagPlan

    from test_prove_support import PLAN_V4, p1_answers, workspace_at_s4

    plan = loads(TagPlan, PLAN_V4.read_text(encoding="utf-8"))
    plan.entries = [e for e in plan.entries if "date" in e.tag]
    assert plan.entries
    paths, ws = workspace_at_s4(tmp_path, P1, plan, pack="nda", origin="executed NDA")
    dates = {k: v for k, v in p1_answers().items() if "date" in k}
    _r, stage = run_stages(ws, overlay="coquill: 3\n", answers=dates)
    assert stage.status == "done", stage.summary
    rec = do_freeze(ws)
    line = next(r for r in rec.reported if r.startswith("leak check:"))
    assert "WARNING: no values to guard from 1 precedent" in line
    assert "stays in the template as written; no check was run" in line
    assert "none found" not in line
    saved = json.loads((ws.dir / "freeze.json").read_text("utf-8"))
    assert line in saved["reported"]


@pytest.mark.req("AUT-8", "AUT-2")
def test_an_adopted_template_says_there_was_nothing_to_guard(tmp_path):
    import shutil

    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.authoring.enrich import enrich
    from coquill_engine.authoring.prove import prove
    from coquill_engine.schema.authoring import ReuseConfirmation, SourceRecord

    from test_prove_support import SPIKE2_TEMPLATE, p1_answers, project

    paths = project(tmp_path)
    ws = wsmod.create(paths, "adopted", entry="S5", now=NOW)
    (ws.dir / "build").mkdir(parents=True)
    shutil.copy2(SPIKE2_TEMPLATE, ws.dir / "build" / "template.docx")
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
    assert enrich(ws, overlay_text(), now=NOW).status == "done"
    assert prove(ws, {"case1": p1_answers()}, now=NOW)[1].status == "done"
    rec = do_freeze(ws)
    line = next(r for r in rec.reported if r.startswith("leak check:"))
    assert "no values to guard" in line and "no check was run" in line
    assert "none found" not in line


@pytest.mark.req("AUT-8")
@pytest.mark.parametrize(
    "planted,value",
    [
        ("Short trading name, e.g. adidas", "adidas"),
        ("Adidas is the usual buyer", "adidas"),
        ("login jsmith2020", "jsmith2020"),
        ("e.g. Ikea", "Ikea"),
    ],
)
def test_a_one_word_value_is_looked_for_whole(tmp_path, planted, value):
    """DESIGN §23: the whole value is always looked for, one word or many."""
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    (root / "coquill.yaml").write_text(f"help: {planted}\n")
    found = leak_check(root, [Guarded(value, "src1", "R002")], fixed=set())
    assert [f["file"] for f in found] == ["coquill.yaml"]


@pytest.mark.req("AUT-8")
def test_a_one_word_value_the_template_itself_says_is_not_a_leak(tmp_path):
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    (root / "coquill.yaml").write_text("help: the courts of Singapore\n")
    found = leak_check(
        root,
        [Guarded("Singapore", "src1", "R024")],
        fixed={"the", "courts", "singapore"},
    )
    assert found == []


def _docx_with_runs(path, runs: list[str]) -> None:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f'<w:r><w:t xml:space="preserve">{r}</w:t></w:r>' for r in runs)
    doc = (
        f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W}">'
        f"<w:body><w:p>{body}</w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)


@pytest.mark.req("AUT-8", "ENG-18")
@pytest.mark.parametrize(
    "runs",
    [
        ["Signed for and on behalf of MERLION ROBO", "TICS PTE LTD"],  # split
        ["Signed for and on behalf of MERLION ROBOTICS PTE LTD"],  # one run
    ],
)
def test_a_value_split_across_runs_is_found(tmp_path, runs):
    """RC3: the template's text is read paragraph by paragraph with the runs
    joined, so a split value (and an upper-case copy) is found."""
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    _docx_with_runs(root / "t.docx", runs)
    found = leak_check(
        root, [Guarded("Merlion Robotics Pte. Ltd.", "src1", "R004")], fixed=set()
    )
    assert [f["file"] for f in found] == ["t.docx:word/document.xml"]


@pytest.mark.req("AUT-8")
def test_split_runs_without_a_value_pass(tmp_path):
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    _docx_with_runs(root / "t.docx", ["Signed for and on behalf of the ", "Supplier"])
    assert (
        leak_check(root, [Guarded("Merlion Robotics", "src1", "R004")], fixed=set())
        == []
    )


@pytest.mark.req("AUT-8")
def test_a_readme_in_the_pack_root_is_searched(tmp_path):
    """RC5: every file freeze keeps in the pack root is searched; a readme
    naming the client blocks, an ordinary one stays."""
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    root = paths.templates / "nda"
    root.mkdir()
    (root / "README.md").write_text("Made for Helios Grid Pte. Ltd.\n")
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "README.md" in exc.value.message
    (root / "README.md").write_text("A mutual NDA for two companies.\n")
    assert do_freeze(ws).status == "ready"
    assert (root / "README.md").is_file()


@pytest.mark.req("AUT-8")
def test_a_leak_ack_overrules_only_the_word_it_names():
    """RC6: an entry naming one matching word leaves the finding standing
    while another word is not overruled; naming the value or every word
    overrules it."""
    from coquill_engine.authoring.freeze import apply_leak_acks

    finding = {
        "file": "coquill.yaml",
        "matching": ["merlion", "robotics"],
        "value": "Merlion Robotics Pte. Ltd.",
        "source_id": "src1",
        "origin": "R004",
    }
    left, done = apply_leak_acks([finding], [{"value": "Robotics", "reason": "x"}])
    assert [f["matching"] for f in left] == [["merlion"]] and done == []
    left, done = apply_leak_acks(
        [finding],
        [{"value": "Robotics", "reason": "x"}, {"value": "Merlion", "reason": "y"}],
    )
    assert left == [] and done[0]["reason"] == "x; y"
    left, done = apply_leak_acks(
        [finding], [{"value": "Merlion Robotics Pte. Ltd.", "reason": "z"}]
    )
    assert left == [] and done[0]["reason"] == "z"


def _docx_with_field(path, instr: str) -> None:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    p = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve">{instr}</w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>terms</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    doc = (
        f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W}">'
        f"<w:body>{p}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", doc)


@pytest.mark.req("AUT-8")
@pytest.mark.parametrize(
    "instr,leaks",
    [
        (' HYPERLINK "https://www.merlion.example/terms" ', True),
        (' HYPERLINK "https://www.example.com/terms" ', False),
    ],
)
def test_field_instructions_are_searched(tmp_path, instr, leaks):
    """RD4: a story part is also read with every tag a space, so text in a
    field instruction (a link target) is searched."""
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    root.mkdir()
    _docx_with_field(root / "t.docx", instr)
    found = leak_check(
        root, [Guarded("Merlion Robotics Pte Ltd", "src1", "R004")], fixed=set()
    )
    assert bool(found) is leaks
    if leaks:  # one finding for the part, not one per reading
        assert len(found) == 1 and found[0]["matching"] == ["merlion"]


@pytest.mark.req("AUT-8")
@pytest.mark.parametrize(
    "content,leaks", [(b"\x00\x01 junk", False), (b"Merlion", True)]
)
def test_a_docx_that_is_not_a_zip_is_searched_as_bytes(tmp_path, content, leaks):
    """RD6: a Word lock file (`~$draft.docx`) never stops freeze."""
    from coquill_engine.authoring.freeze import Guarded, leak_check

    root = tmp_path / "pack"
    (root / "notes").mkdir(parents=True)
    (root / "notes" / "~$draft.docx").write_bytes(content)
    found = leak_check(root, [Guarded("Merlion Robotics", "src1", "R004")], fixed=set())
    assert bool(found) is leaks
