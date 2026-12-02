"""ENG-11: ``migrate`` turns a v2/v3 ``config.yaml`` into ``coquill.yaml`` and
preserves v3 output by default.

The "before" golden is v3's own render of the spike 1 consulting agreement
(``tests/corpus/spike1/v3_rendered/``) for both answers files. Neither
answers file holds ``&``, ``<`` or a yes/no word in a text field, so v3's
escaping and coercion defects (D4, D6) do not touch them and "identical"
applies in full to the document body. What differs is the metadata v4
scrubs from every output (ENG-18), asserted part by part below.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from k_helpers import SPIKE1, V3

ANSWERS = ["merlion_robotics", "northwind_hospitality"]

#: Parts v4 rewrites or removes in every output because of the metadata
#: scrub (ENG-18), and nothing else: the body, styles, numbering, theme,
#: fonts and the thumbnail are byte-identical to v3's render.
SCRUBBED_CHANGED = {
    "[Content_Types].xml",  # loses the webSettings / customXml entries
    "docProps/core.xml",  # creator, description, title... removed
    "docProps/app.xml",
    "word/_rels/document.xml.rels",  # loses the webSettings / customXml rels
    "word/settings.xml",  # rsids, attachedTemplate etc. removed
}
SCRUBBED_REMOVED = {
    "word/webSettings.xml",
    "customXml/item1.xml",
    "customXml/_rels/item1.xml.rels",
    "customXml/itemProps1.xml",
}


def _migrate_and_fill(project, *, typed: bool = False) -> dict[str, Path]:
    pack = project.spike1()
    argv = ["migrate", "consulting_agreement", "--write"] + (
        ["--typed"] if typed else []
    )
    r = project.cli(*argv)
    assert r.code == 0, r.out
    outs = {}
    for name in ANSWERS:
        r = project.json(
            "fill",
            "consulting_agreement",
            "--answers",
            str(SPIKE1 / "pack" / f"answers_{name}.json"),
            "--no-pdf",
        )
        assert r.code == 0, r.out
        docx = [o["path"] for o in r.data["outputs"] if o["kind"] == "docx"][0]
        outs[name] = project.root / docx
    assert (pack / "config.yaml").is_file()
    return outs


@pytest.mark.req("ENG-11")
def test_spike1_migrates_and_renders_identically(project):
    """Acceptance: the v3 consulting agreement's config.yaml migrates, and
    the template renders identically before (v3) and after (v4 + overlay)."""
    from coquill_engine.word.text import docx_to_text

    outs = _migrate_and_fill(project)
    for name, v4 in outs.items():
        v3 = SPIKE1 / "v3_rendered" / f"{name}.docx"
        with zipfile.ZipFile(v3) as a, zipfile.ZipFile(v4) as b:
            old, new = set(a.namelist()), set(b.namelist())
            assert old - new == SCRUBBED_REMOVED, name
            assert new <= old
            differ = {n for n in old & new if a.read(n) != b.read(n)}
            assert differ == SCRUBBED_CHANGED, (name, differ)
            # text AND formatting: the whole body part, byte for byte
            assert a.read("word/document.xml") == b.read("word/document.xml")
        assert docx_to_text(v4) == docx_to_text(v3)


@pytest.mark.req("ENG-11")
def test_without_migration_v4_would_not_render_unattended(project):
    """Why the default keeps v3's types: unmigrated, v4 reads
    compensation_amount as money and an unattended fill stops to confirm
    the currency, and every *_date would be reformatted."""
    project.spike1()
    (project.root / "templates/consulting_agreement/config.yaml").unlink()
    r = project.json(
        "fill",
        "consulting_agreement",
        "--answers",
        str(SPIKE1 / "pack" / "answers_merlion_robotics.json"),
        "--no-pdf",
    )
    assert r.code == 3
    assert any(g["field"] == "compensation_amount" for g in r.data["gaps"])


@pytest.mark.req("ENG-11")
def test_typed_keeps_the_v2_types(project):
    from coquill_engine import yamlio

    pack = project.spike1()
    r = project.json("migrate", "consulting_agreement", "--typed")
    assert r.code == 0
    overlay = yamlio.load(r.data["payload"]["overlay"])
    fields = overlay["fields"]
    assert "type" not in fields["agreement_date"]  # stays date, as derived
    assert fields["compensation_amount"]["type"] == "number"
    assert "type" not in fields["milestones"]["fields"]["due_date"]
    assert not (pack / "coquill.yaml").exists()


@pytest.mark.req("ENG-11")
def test_default_keeps_text_and_says_why(project):
    from coquill_engine import yamlio

    project.spike1()
    r = project.json("migrate", "consulting_agreement")
    payload = r.data["payload"]
    overlay = yamlio.load(payload["overlay"])
    f = overlay["fields"]
    for name in ("agreement_date", "client_email", "compensation_amount"):
        assert f[name]["type"] == "text", name
    assert f["milestones"]["fields"]["due_date"]["type"] == "text"
    assert f["milestones"]["min_items"] == "1"  # len(milestones) >= 1
    assert f["client_name"]["ask"] == "What is the client's full legal name?"
    assert f["client_name"]["help"] == "e.g. Merlion Robotics Pte. Ltd."
    assert any("migrate --typed" in n for n in payload["notes"])
    assert any("condition" in n for n in payload["notes"])  # group condition
    # every note is also a checks line
    assert len([c for c in r.data["checks"] if c["status"] == "warn"]) == len(
        payload["notes"]
    )


# ------------------------------------------------------------ never overwrites


@pytest.mark.req("ENG-11")
def test_dry_run_writes_nothing(project):
    pack = project.spike1()
    before = project.snapshot(pack)
    r = project.json("migrate", "consulting_agreement")
    assert r.code == 0
    assert r.data["payload"]["written"] is None
    assert r.data["payload"]["overlay"].count("coquill:") == 1
    assert project.snapshot(pack) == before


@pytest.mark.req("ENG-11")
def test_write_keeps_config_and_refuses_to_overwrite(project):
    pack = project.spike1()
    config = (pack / "config.yaml").read_bytes()
    assert project.cli("migrate", "consulting_agreement", "--write").code == 0
    written = (pack / "coquill.yaml").read_bytes()
    assert (pack / "config.yaml").read_bytes() == config
    r = project.json("migrate", "consulting_agreement", "--write")
    assert r.code == 12
    assert r.data["error"]["code"] == "E_STATE"
    assert (pack / "coquill.yaml").read_bytes() == written
    # a dry run refuses too: there is nothing to migrate onto
    assert project.cli("migrate", "consulting_agreement").code == 12


@pytest.mark.req("ENG-11")
def test_no_config_is_not_found(project):
    pack = project.spike1()
    (pack / "config.yaml").unlink()
    r = project.json("migrate", "consulting_agreement")
    assert r.code == 6
    assert "config.yaml" in r.data["error"]["message"]
    assert project.cli("migrate", "no_such_pack").code == 6


@pytest.mark.req("ENG-11", "AUT-12")
def test_migrated_overlay_lints_without_error(project):
    project.spike1()
    project.cli("migrate", "consulting_agreement", "--write")
    r = project.json("lint", "consulting_agreement")
    assert r.code == 0, r.out
    errors = [f for f in r.data["payload"]["findings"] if f["severity"] == "error"]
    assert errors == []


@pytest.mark.req("ENG-11", "ENG-7")
def test_old_pack_mismatch_stays_visible(project):
    """consulting_agreement_old configures ``cheque`` where the template
    tests ``check``: migration carries the configured choices over, so lint
    reports TPL013 instead of the mismatch disappearing."""
    project.copy_pack(V3 / "consulting_agreement_old")
    r = project.json("migrate", "consulting_agreement_old", "--write")
    assert r.code == 0, r.out
    notes = r.data["payload"]["notes"]
    assert any("tests check" in n and "TPL013" in n for n in notes), notes
    lint = project.json("lint", "consulting_agreement_old")
    assert lint.code == 9
    errors = [
        (f["code"], f["subject"])
        for f in lint.data["payload"]["findings"]
        if f["severity"] == "error"
    ]
    assert errors == [("TPL013", "payment_method")]


# ------------------------------------------------------- v3 Markdown and HTML


@pytest.mark.req("ENG-11", "ENG-9")
@pytest.mark.parametrize(
    "pack,file,fmt",
    [
        ("invoice", "invoice.html", "HTML"),
        ("meeting_notes", "meeting_notes.md", "Markdown"),
    ],
)
def test_markdown_and_html_packs_are_refused(project, pack, file, fmt):
    folder = project.copy_pack(V3 / pack)
    before = project.snapshot(folder)
    r = project.json("migrate", pack, "--write")
    assert r.code == 9
    msg = r.data["error"]["message"]
    assert file in msg and fmt in msg and "Word templates only" in msg
    assert project.snapshot(folder) == before


@pytest.mark.req("ENG-11", "D4", "D6")
def test_the_goldens_do_not_touch_v3s_escaping_or_coercion_defects():
    """The premise of 'identical': no answer holds an XML special character
    or a yes/no word in a text field, where v3 was wrong (D4 unescaped
    output, D6 string coercion) and v4 would rightly differ."""
    import json

    for name in ANSWERS:
        data = json.loads((SPIKE1 / "pack" / f"answers_{name}.json").read_text())
        flat = json.dumps(data)
        assert not any(c in flat for c in "&<>")
        strings = [v for v in data.values() if isinstance(v, str)]
        assert not any(
            v.strip().lower() in ("yes", "no", "true", "false") for v in strings
        )


@pytest.mark.req("ENG-11", "D4", "D6")
def test_where_v3_was_wrong_v4_prints_the_correct_text(project, tmp_path):
    """An ampersand in a name (v3 wrote it unescaped: a corrupt document,
    D4) and a 'No' typed into a text field (v3 coerced it, D6) print as typed
    after migration."""
    import json

    from coquill_engine.word.text import docx_to_text

    project.spike1()
    assert project.cli("migrate", "consulting_agreement", "--write").code == 0
    data = json.loads((SPIKE1 / "pack" / "answers_merlion_robotics.json").read_text())
    data["client_name"] = "Raman & Tan <Asia> Pte. Ltd."
    data["governing_law"] = "No"
    answers = tmp_path / "a.json"
    answers.write_text(json.dumps(data), encoding="utf-8")
    r = project.json(
        "fill", "consulting_agreement", "--answers", str(answers), "--no-pdf"
    )
    assert r.code == 0, r.out
    docx = (
        project.root / [o["path"] for o in r.data["outputs"] if o["kind"] == "docx"][0]
    )
    text = docx_to_text(docx)
    assert "Raman & Tan <Asia> Pte. Ltd." in text
    assert "the laws of No" in text


@pytest.mark.req("ENG-11")
def test_typed_overlays_lint_and_flag_strict_rules(project):
    """--typed carries dates, today defaults, the DD/MM/YYYY hint as a format
    and the comparison rules; each overlay lints with no error of its own."""
    from coquill_engine import yamlio

    project.spike1()
    project.copy_pack(V3 / "consulting_agreement_old")
    for pack in ("consulting_agreement", "consulting_agreement_old"):
        assert project.cli("migrate", pack, "--write", "--typed").code == 0
    lint = project.json("lint", "consulting_agreement")
    assert lint.code == 0
    assert [
        f for f in lint.data["payload"]["findings"] if f["severity"] == "error"
    ] == []
    old = project.root / "templates" / "consulting_agreement_old" / "coquill.yaml"
    text = old.read_text()
    overlay = yamlio.load(text)
    assert overlay["fields"]["effective_date"]["default"] == "today"
    assert overlay["fields"]["effective_date"]["format"] == "dd/MM/yyyy"
    assert [r["check"] for r in overlay["rules"]] == [
        "client_signature_date > effective_date",
        "consultant_signature_date > effective_date",
    ]
    assert "inclusive comparison" in text  # the note on the strict rules
    lint = project.json("lint", "consulting_agreement_old")
    errors = [
        f["code"] for f in lint.data["payload"]["findings"] if f["severity"] == "error"
    ]
    assert errors == ["TPL013"]
