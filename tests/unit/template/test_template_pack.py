"""ENG-9 / D9: exactly one template file per pack, chosen deterministically;
otherwise stop. v3 Markdown/HTML templates are refused by name."""

from __future__ import annotations

from pathlib import Path

import pytest

from coquill_engine.errors import PackLayoutError, TemplateNotFound
from coquill_engine.template import pack as pack_mod
from coquill_engine.template.pack import (
    choose_template,
    list_packs,
    load_pack,
    resolve_for_job,
)

V3 = Path(__file__).resolve().parents[2] / "corpus" / "v3_packs"


def codes(findings) -> list[str]:
    return [f.code for f in findings]


@pytest.mark.req("ENG-9", "D9")
@pytest.mark.parametrize("reverse", [False, True])
def test_bonterms_readme_is_never_chosen(monkeypatch, reverse):
    if reverse:  # v3 picked Readme.md under a reversed os.listdir order
        real = Path.iterdir
        monkeypatch.setattr(Path, "iterdir", lambda self: reversed(list(real(self))))
    path, findings = choose_template(V3 / "Bonterms_Mutual_NDA")
    assert path is not None and path.name == "Bonterms-Mutual-NDA.docx"
    assert findings == []


@pytest.mark.req("ENG-9")
@pytest.mark.parametrize(
    "pack,file,fmt",
    [
        ("invoice", "invoice.html", "HTML"),
        ("meeting_notes", "meeting_notes.md", "Markdown"),
    ],
)
def test_v3_markdown_and_html_refused_with_a_message_naming_the_file(pack, file, fmt):
    path, findings = choose_template(V3 / pack)
    assert path is None
    pck3 = [f for f in findings if f.code == "PCK003"]
    assert len(pck3) == 1
    assert file in pck3[0].message and "Word templates only" in pck3[0].message
    assert fmt in pck3[0].message
    with pytest.raises(PackLayoutError) as info:
        load_pack(str(V3 / pack), [])
    assert file in info.value.message
    assert info.value.exit_code == 9
    if pack == "meeting_notes":  # config.yaml and no coquill.yaml
        assert "PCK004" in codes(findings)


def _touch(d: Path, *names: str, text: str = "x") -> None:
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        (d / n).write_text(text, encoding="utf-8")


@pytest.mark.req("ENG-9", "D9")
def test_layout_cases(tmp_path):
    cases = {
        "none": ([], ["PCK001"], None),
        "two": (["b.docx", "a.docx"], ["PCK002"], None),
        "lock_and_hidden": (["~$a.docx", ".b.docx", "c.docx"], [], "c.docx"),
        "upper": (["NDA.DOCX"], [], "NDA.DOCX"),
        "old_format": (["nda.doc", "notes.md"], ["PCK006"], None),
        "dotx": (["nda.dotx"], ["PCK006"], None),
        "md_without_tags": (["Readme.md"], ["PCK001"], None),
        "v3_manifest": (["t.docx", "manifest.yaml"], ["PCK005"], "t.docx"),
    }
    for name, (files, expected, chosen) in cases.items():
        d = tmp_path / name
        d.mkdir()
        _touch(d, *files)
        (d / "tests").mkdir()
        (d / "tests" / "other.docx").write_text("x")  # subfolders never count
        path, findings = choose_template(d)
        assert codes(findings) == expected, name
        assert (path.name if path else None) == chosen, name
    _, findings = choose_template(tmp_path / "two")
    assert "a.docx, b.docx" in findings[0].message  # sorted


@pytest.mark.req("ENG-9")
def test_load_list_and_resolve(tmp_path):
    from coquill_engine import util

    root = tmp_path / "templates"
    _touch(root / "nda", "nda.docx", "coquill.yaml")
    _touch(root / "empty")
    _touch(root / ".hidden", "x.docx")
    p = load_pack("nda", [root])
    assert p.name == "nda" and p.template.name == "nda.docx"
    assert p.overlay == root / "nda" / "coquill.yaml" and p.writable
    assert load_pack(str(root / "nda"), []).template == p.template
    assert list_packs([root]) == [root / "nda"]
    with pytest.raises(TemplateNotFound):
        load_pack("nope", [root])

    sha = util.sha256_file(p.template)
    assert resolve_for_job(str(root / "nda"), "nda", sha, []).dir == root / "nda"
    # moved pack: found by name in the search dirs
    assert (
        resolve_for_job(str(tmp_path / "gone"), "nda", sha, [root]).dir == root / "nda"
    )
    # resume --template
    upload = tmp_path / "upload.docx"
    upload.write_text("x")
    assert resolve_for_job("", "nda", sha, [], override=upload).template == upload
    with pytest.raises(TemplateNotFound) as info:
        resolve_for_job(str(tmp_path / "gone"), "other", sha, [root])
    assert info.value.details["template_sha256"] == sha


@pytest.mark.req("ENG-9")
def test_pack_module_imports_without_heavy_dependencies():
    assert pack_mod.TEMPLATE_SUFFIXES == (".docx",)
