"""PKG-11 and PKG-3: the built skill folder, the archive and the vendored tree."""

from __future__ import annotations

import ast
import hashlib
import runpy
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VENDOR = REPO / "vendor"
ENTRY = REPO / "coquill" / "skills" / "coquill" / "scripts" / "coquill.py"

MAX_COMPANION_FILES = 20  # Microsoft Copilot Cowork, per skill (report 05 section 2.4)
MAX_SKILL_BYTES = 10 * 1000 * 1000  # PRD PKG-11: 10 MB
MAX_FILE_BYTES = 5 * 1024 * 1024  # plugin directory stops validation at 5 MiB

VENDORED_IMPORTS = ["jinja2", "markupsafe", "yaml", "docx", "docxtpl"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def versions() -> list[dict]:
    return tomllib.loads((VENDOR / "VERSIONS.toml").read_text(encoding="utf-8"))[
        "package"
    ]


# --- PKG-11: the built skill folder -------------------------------------------


@pytest.mark.req("PKG-11")
def test_built_skill_within_companion_file_and_size_limits(built_skill):
    files = [p for p in built_skill.rglob("*") if p.is_file()]
    companions = [
        p for p in files if p.relative_to(built_skill).as_posix() != "SKILL.md"
    ]
    total = sum(p.stat().st_size for p in files)
    listing = "\n".join(p.relative_to(built_skill).as_posix() for p in companions)
    assert len(companions) <= MAX_COMPANION_FILES, listing
    assert total <= MAX_SKILL_BYTES, f"{total} bytes"
    for p in files:
        assert p.stat().st_size < MAX_FILE_BYTES, p
        rel = p.relative_to(built_skill)
        assert not any(part.startswith(".") for part in rel.parts), rel
        assert "__pycache__" not in rel.parts, rel


@pytest.mark.req("PKG-11")
def test_archive_holds_engine_and_every_vendored_package(built_skill):
    with zipfile.ZipFile(built_skill / "scripts" / "coquill.pyz") as zf:
        names = zf.namelist()
    tops = {n.split("/")[0] for n in names}
    assert "coquill_engine" in tops
    assert {
        "jinja2",
        "markupsafe",
        "yaml",
        "docx",
        "docxtpl",
        "typing_extensions.py",
    } <= tops
    assert not any(n.startswith(("LICENSES/", "VERSIONS.toml")) for n in names)
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
    assert "docx/templates/default.docx" in names
    assert not any(n.startswith("docx/templates/default-docx-template/") for n in names)


# --- PKG-3: reproducible build, pinned versions, licences ---------------------


@pytest.mark.req("PKG-3")
def test_build_is_reproducible(make_skill, tmp_path):
    first = make_skill(tmp_path / "a")
    second = make_skill(tmp_path / "b")
    archive = Path("scripts", "coquill.pyz")
    assert sha256(first / archive) == sha256(second / archive)
    licences = Path("scripts", "LICENSES", "THIRD_PARTY_LICENSES.txt")
    assert sha256(first / licences) == sha256(second / licences)
    with zipfile.ZipFile(first / archive) as zf:
        infos = zf.infolist()
    assert [i.filename for i in infos] == sorted(i.filename for i in infos)
    assert {i.date_time for i in infos} == {(1980, 1, 1, 0, 0, 0)}


@pytest.mark.req("PKG-3")
def test_licences_ship_in_one_file(built_skill):
    licence_dir = built_skill / "scripts" / "LICENSES"
    assert [p.name for p in licence_dir.iterdir()] == ["THIRD_PARTY_LICENSES.txt"]
    text = (licence_dir / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    for pkg in versions():
        assert f"{pkg['name']} {pkg['version']} ({pkg['licence']})" in text
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "Version 2.1, February 1999" in text


@pytest.mark.req("PKG-3")
def test_checked_in_licence_file_is_current():
    """scripts/LICENSES/ is committed; it must match what the build would write."""
    import build_pyz

    committed = ENTRY.parent / "LICENSES" / "THIRD_PARTY_LICENSES.txt"
    assert committed.is_file(), "run `uv run python tools/build_pyz.py`"
    assert committed.read_text(encoding="utf-8") == build_pyz.licence_text(VENDOR)


@pytest.mark.req("PKG-3")
def test_vendor_tree_matches_versions_file():
    pkgs = versions()
    for pkg in pkgs:
        assert len(pkg["sha256"]) == 64
        assert (VENDOR / "LICENSES" / f"{pkg['name']}.txt").is_file(), pkg["name"]
        for include in pkg["include"]:
            assert (VENDOR / include.rstrip("/")).exists(), include
            for trimmed in pkg.get("trim", []):
                assert not (VENDOR / trimmed.rstrip("/")).exists(), trimmed
    expected = {i.rstrip("/") for pkg in pkgs for i in pkg["include"]}
    actual = {p.name for p in VENDOR.iterdir()} - {
        "LICENSES",
        "VERSIONS.toml",
        "__pycache__",
    }
    assert actual == expected
    docxtpl = next(p for p in pkgs if p["name"] == "docxtpl")
    assert docxtpl["trim"] == [], "docxtpl (LGPL-2.1) must be vendored unmodified"
    assert not (VENDOR / "lxml").exists()


@pytest.mark.req("PKG-3")
def test_vendor_tree_is_byte_identical_to_pinned_sources():
    """Re-derive vendor/ from the cached, hash-checked sources and diff."""
    cache = REPO / "build" / "vendor-cache"
    if not all((cache / p["source"]).is_file() for p in versions()):
        pytest.skip("source archives not cached; run `uv run python tools/vendor.py`")
    proc = subprocess.run(
        [sys.executable, str(REPO / "tools" / "vendor.py"), "--check", "--offline"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.req("PKG-3")
def test_vendored_packages_are_not_installed_in_the_venv():
    """Tests must exercise the vendored copies, so the venv must not shadow them."""
    code = (
        "import importlib.util, json;"
        f"print(json.dumps([n for n in {VENDORED_IMPORTS!r} "
        "if importlib.util.find_spec(n) is not None]))"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    assert proc.stdout.strip() == "[]"


@pytest.mark.req("PKG-3")
def test_tests_import_the_vendored_copies():
    import docxtpl
    import jinja2
    import yaml

    for module in (docxtpl, jinja2, yaml):
        assert Path(module.__file__).resolve().is_relative_to(VENDOR), module.__file__


# --- The entry script ---------------------------------------------------------


@pytest.mark.req("PKG-3")
def test_entry_script_parses_on_old_pythons():
    """Old interpreters must reach the version check instead of a SyntaxError."""
    ast.parse(ENTRY.read_text(encoding="utf-8"), feature_version=(3, 7))


@pytest.mark.req("PKG-3")
def test_entry_script_explains_old_python():
    ns = runpy.run_path(str(ENTRY), run_name="coquill_entry")
    message = ns["python_too_old_message"]((3, 10, 4, "final", 0))
    assert "needs Python 3.11 or later" in message and "3.10" in message
    assert ns["python_too_old_message"]((3, 11, 0, "final", 0)) is None


@pytest.mark.req("PKG-11")
def test_entry_script_reports_missing_archive(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "coquill.py").write_bytes(ENTRY.read_bytes())
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(scripts / "coquill.py")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
    assert "engine archive is missing" in proc.stderr
    assert "tools/build_pyz.py" in proc.stderr
