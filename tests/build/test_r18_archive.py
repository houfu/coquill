"""R18: the engine's dependencies run from the built archive.

Every test runs in a fresh interpreter whose sys.path holds the standard library,
the venv's lxml and the built skill only: no vendor/, no engine/, no
site-packages. That is the situation on a host that has lxml and nothing else.
"""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.req("R18")

# Loads scripts/coquill.py the way a host would run it, minus calling the engine.
BOOTSTRAP = """
import json, os, runpy, sys
entry, lxml_dir, cache = sys.argv[1:4]
sys.path.insert(0, lxml_dir)
entry_ns = runpy.run_path(entry, run_name="coquill_entry")
docx_dir = entry_ns["bootstrap"](cache_root=cache)
ARCHIVE = entry_ns["ARCHIVE"]
def origin(name):
    __import__(name)
    return os.path.realpath(sys.modules[name].__file__)
"""

ARCHIVE_ONLY = """
import json, os, sys
archive, lxml_dir = sys.argv[1:3]
sys.path[0:0] = [archive, lxml_dir]
"""


def document_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return re.sub(r"<[^>]+>", "", xml)


def entry_args(skill: Path, lxml_dir: Path, cache: Path) -> list[str]:
    return [str(skill / "scripts" / "coquill.py"), str(lxml_dir), str(cache)]


def test_python_docx_defaults_fail_inside_a_plain_archive(
    built_skill, lxml_only, run_clean
):
    """Documents the failure the bootstrap exists for.

    python-docx builds paths to templates/default*.{docx,xml} from __file__,
    which inside a zip points into the archive file. If python-docx ever reads
    them through importlib.resources instead, this test fails and the unpack
    step in coquill.py can be reconsidered.
    """
    code = ARCHIVE_ONLY + """
import docx
results = {}
def attempt(label, fn):
    try:
        fn()
        results[label] = "ok"
    except Exception as exc:
        results[label] = type(exc).__name__
attempt("default_document", lambda: docx.Document())
def header():
    from docx.parts.hdrftr import HeaderPart
    HeaderPart._default_header_xml()
attempt("default_header", header)
results["docx_from"] = docx.__file__
print(json.dumps(results))
"""
    archive = built_skill / "scripts" / "coquill.pyz"
    out = run_clean(code, str(archive), str(lxml_only))
    assert out["docx_from"].startswith(str(archive))
    assert out["default_document"] == "PackageNotFoundError"
    assert out["default_header"] == "NotADirectoryError"


def test_renders_consulting_agreement_from_built_skill(
    built_skill, lxml_only, example_dir, run_clean, tmp_path
):
    rendered = tmp_path / "agreement.docx"
    code = BOOTSTRAP + """
template, answers, output = sys.argv[4:7]
from docxtpl import DocxTemplate
doc = DocxTemplate(template)
with open(answers, encoding="utf-8") as handle:
    doc.render(json.load(handle))
doc.save(output)
names = ["docxtpl", "docx", "jinja2", "markupsafe", "yaml", "typing_extensions", "lxml"]
print(json.dumps({
    "archive": os.path.realpath(ARCHIVE),
    "docx_dir": os.path.realpath(docx_dir),
    "origins": {n: origin(n) for n in names},
    "path": sys.path,
}))
"""
    out = run_clean(
        code,
        *entry_args(built_skill, lxml_only, tmp_path / "cache"),
        str(example_dir / "consulting_agreement.docx"),
        str(example_dir / "answers_merlion_robotics.json"),
        str(rendered),
    )

    archive, origins = out["archive"], out["origins"]
    for name in ("docxtpl", "jinja2", "markupsafe", "yaml", "typing_extensions"):
        assert origins[name].startswith(archive + "/"), (name, origins[name])
    assert origins["docx"].startswith(out["docx_dir"] + "/")
    # compare resolved paths: the environment may sit behind a symlink (/tmp on macOS)
    lxml_home = Path(__import__("lxml").__file__).resolve().parent
    assert str(Path(origins["lxml"]).resolve()).startswith(str(lxml_home))
    repo = str(Path(__file__).resolve().parents[2])
    for entry in out["path"]:
        assert not entry.startswith(repo + "/vendor"), entry
        assert not entry.startswith(repo + "/engine"), entry

    text = document_text(rendered)
    assert "Merlion Robotics Pte. Ltd." in text
    assert "Priya Raman" in text
    assert "{{" not in text and "{%" not in text


def test_python_docx_default_parts_work_after_bootstrap(
    built_skill, lxml_only, run_clean, tmp_path
):
    """Each python-docx call that reads a default file from disk now succeeds."""
    saved = tmp_path / "new.docx"
    code = BOOTSTRAP + """
import docx
doc = docx.Document()                                  # templates/default.docx
section = doc.sections[0]
section.header.is_linked_to_previous = False           # default-header.xml
section.footer.is_linked_to_previous = False           # default-footer.xml
para = doc.add_paragraph("Hello")
doc.add_comment(para.runs, text="note", author="test")  # default-comments.xml
from docx.parts.styles import StylesPart
from docx.parts.settings import SettingsPart
StylesPart._default_styles_xml()                       # default-styles.xml
SettingsPart._default_settings_xml()                   # default-settings.xml
doc.save(sys.argv[4])
print(json.dumps({"docx": origin("docx")}))
"""
    out = run_clean(
        code, *entry_args(built_skill, lxml_only, tmp_path / "cache"), str(saved)
    )
    assert "coquill-" in out["docx"]
    assert "Hello" in document_text(saved)


def test_unpacked_folder_is_private_and_reused(
    built_skill, lxml_only, run_clean, tmp_path
):
    code = BOOTSTRAP + """
print(json.dumps({"docx_dir": docx_dir, "mode": os.stat(docx_dir).st_mode & 0o777}))
"""
    args = entry_args(built_skill, lxml_only, tmp_path / "cache")
    first, second = run_clean(code, *args), run_clean(code, *args)
    assert first["docx_dir"] == second["docx_dir"]
    assert first["mode"] == 0o700
    assert Path(first["docx_dir"], "docx", "templates", "default.docx").is_file()
    assert [p.name for p in (tmp_path / "cache").iterdir()] == [
        Path(first["docx_dir"]).name
    ]


@pytest.mark.parametrize(
    "damage", [".complete", "docx/templates/default.docx", "docx/api.py"]
)
def test_unpacked_folder_heals_after_temp_cleanup(
    built_skill, lxml_only, run_clean, tmp_path, damage
):
    """Temp cleaners delete unread files; the next run must rebuild, not break."""
    code = BOOTSTRAP + """
import docx
docx.Document()
print(json.dumps({"docx_dir": docx_dir}))
"""
    cache = tmp_path / "cache"
    args = entry_args(built_skill, lxml_only, cache)
    first = run_clean(code, *args)
    Path(first["docx_dir"], damage).unlink()
    second = run_clean(code, *args)
    assert second["docx_dir"] == first["docx_dir"]
    assert Path(first["docx_dir"], damage).is_file()
    assert [p.name for p in cache.iterdir()] == [Path(first["docx_dir"]).name]


def test_unpacked_folder_not_ours_is_not_used(
    built_skill, lxml_only, run_clean, tmp_path
):
    """A same-named folder others can write to is ignored; a private copy is used."""
    code = BOOTSTRAP + """
import docx
docx.Document()
print(json.dumps({"docx_dir": docx_dir, "docx": origin("docx")}))
"""
    cache = tmp_path / "cache"
    args = entry_args(built_skill, lxml_only, cache)
    first = run_clean(code, *args)
    planted = Path(first["docx_dir"])
    planted.chmod(0o777)
    second = run_clean(code, *args)
    assert second["docx_dir"] != first["docx_dir"]
    assert second["docx"].startswith(os.path.realpath(second["docx_dir"]))
    # The private copy is removed when the process exits.
    assert sorted(p.name for p in cache.iterdir()) == [planted.name]
    planted.chmod(0o700)


@pytest.mark.req("PKG-3")
def test_dependencies_are_pure_python(built_skill, lxml_only, run_clean, tmp_path):
    code = BOOTSTRAP + """
import yaml, markupsafe
print(json.dumps({
    "libyaml": yaml.__with_libyaml__,
    "markupsafe_impl": markupsafe._escape_inner.__module__,
}))
"""
    out = run_clean(code, *entry_args(built_skill, lxml_only, tmp_path / "cache"))
    assert out["libyaml"] is False
    assert out["markupsafe_impl"] == "markupsafe._native"
    with zipfile.ZipFile(built_skill / "scripts" / "coquill.pyz") as zf:
        native = [n for n in zf.namelist() if n.endswith((".so", ".pyd", ".dll", ".c"))]
    assert native == []
