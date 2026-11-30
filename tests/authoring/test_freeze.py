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
    monkeypatch.setenv("COQUILL_NOW", NOW)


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

    paths, ws = spike2_workspace(tmp_path)
    replace_in_part(
        ws.dir / "build" / "template.docx",
        "word/document.xml",
        "irreparable harm",
        "serious irreparable harm",
    )
    _r, stage = run_stages(ws)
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
    assert "serious irreparable" in out["error"]["details"]["deviations"][0]["after"]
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
    assert [lk["file"] for lk in exc.value.details["leaks"]] == [
        "tests/extra.answers.yaml"
    ]


@pytest.mark.req("AUT-8", "ENG-18")
def test_leak_in_the_template_metadata_fails_the_freeze(tmp_path):
    """A document property the overlay keeps (scrub.keep) still carries the
    client's name: the scrub leaves it, the leak check catches it."""
    from coquill_engine.errors import FreezeBlocked

    paths, ws = spike2_workspace(tmp_path)
    docx = ws.dir / "build" / "template.docx"
    core = zipfile.ZipFile(docx).read("docProps/core.xml").decode("utf-8")
    assert "<dc:title>" in core or "<dc:title/>" in core
    old = core[core.index("<dc:title") : core.index("</dc:title>") + 11]
    replace_in_part(
        docx,
        "docProps/core.xml",
        old,
        "<dc:title>NDA with Helios Grid Pte. Ltd.</dc:title>",
    )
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
def test_template_changed_after_the_proof_blocks(tmp_path):
    from coquill_engine.errors import FreezeBlocked

    paths, ws = proved(tmp_path)
    replace_in_part(
        ws.dir / "build" / "template.docx",
        "word/document.xml",
        "irreparable harm",
        "irreparable  harm",
    )
    with pytest.raises(FreezeBlocked) as exc:
        do_freeze(ws)
    assert "changed since it was proved" in exc.value.message


@pytest.mark.req("AUT-8")
def test_leak_check_unit():
    from coquill_engine.authoring.freeze import leak_check, mask

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "coquill.yaml").write_text("help: use ACME TRADING\n")
        values = [("Acme Trading", "src1"), ("Singapore", "src1"), ("abc", "src1")]
        leaks = leak_check(root, values, template_text="governed by Singapore law")
        assert [(lk.file, lk.value) for lk in leaks] == [
            ("coquill.yaml", "Acme Trading")
        ]
    assert mask("Acme Trading") == "Ac…g"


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
    it moves that template into versions/unfrozen-<sha>/, never deletes it."""
    import shutil

    from test_prove_support import SPIKE2_TEMPLATE

    paths, ws = proved(tmp_path)
    root = paths.templates / "nda"
    root.mkdir()
    shutil.copy2(SPIKE2_TEMPLATE, root / "old_nda.docx")
    (root / "coquill.yaml").write_text("coquill: 3\n", encoding="utf-8")
    old_sha = sha(root / "old_nda.docx")
    rec = do_freeze(ws)
    kept = root / "versions" / f"unfrozen-{old_sha[:12]}"
    assert sha(kept / "old_nda.docx") == old_sha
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
