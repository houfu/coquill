"""``word.pdf`` (WP-C1): LibreOffice PDF that soft-fails (ENG-14, D11).

soffice is not installed on the development machine; CI has it. The
missing-soffice path is forced (empty PATH, no fallback locations) so it is
real everywhere. Success, failure and timeout use a fake ``soffice`` script
on a temporary PATH that records how it was called.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from coquill_engine.word import pdf

pytestmark = pytest.mark.skipif(os.name != "posix", reason="fake soffice is a script")

FAKE = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
log = {log!r}
with open(log, "w") as fh:
    json.dump({{"args": args, "home": os.environ.get("HOME"),
               "tmpdir": os.environ.get("TMPDIR"), "cwd": os.getcwd()}}, fh)
mode = {mode!r}
if mode == "sleep":
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    time.sleep(60)
if mode == "fail":
    sys.stderr.write("Error: source file could not be loaded\\n")
    sys.exit(1)
outdir = args[args.index("--outdir") + 1]
stem = os.path.splitext(os.path.basename(args[-1]))[0]
# leave litter in the profile and tmp dirs, as LibreOffice does
profile = [a for a in args if a.startswith("-env:UserInstallation=")][0]
os.makedirs(os.path.join(profile.split("file://", 1)[1], "user"), exist_ok=True)
if mode == "ok":
    with open(os.path.join(outdir, stem + ".pdf"), "wb") as fh:
        fh.write(b"%PDF-1.4 fake")
if mode in ("empty", "html"):
    with open(os.path.join(outdir, stem + ".pdf"), "wb") as fh:
        fh.write(b"" if mode == "empty" else b"<html>not a pdf</html>")
sys.exit(0)
"""


def install_fake(tmp_path: Path, monkeypatch, mode: str) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "call.json"
    exe = bindir / "soffice"
    exe.write_text(FAKE.format(python=sys.executable, log=str(log), mode=mode))
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(pdf, "FALLBACK_LOCATIONS", ())
    return log


@pytest.fixture
def docx(tmp_path: Path) -> tuple[Path, Path]:
    out_dir = tmp_path / "job"
    out_dir.mkdir()
    d = out_dir / "agreement.docx"
    d.write_bytes(b"PK fake docx")
    return d, out_dir


@pytest.mark.req("ENG-14", "D11")
def test_no_soffice_is_a_soft_failure(tmp_path, monkeypatch, docx):
    d, out_dir = docx
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setattr(pdf, "FALLBACK_LOCATIONS", ())
    assert pdf.find_soffice() is None
    result = pdf.convert(d, out_dir)
    assert result.ok is False and result.path is None
    assert "not installed" in result.reason
    assert sorted(p.name for p in out_dir.iterdir()) == ["agreement.docx"]


@pytest.mark.req("ENG-14", "D11")
def test_success_with_the_sandbox_safe_call(tmp_path, monkeypatch, docx):
    d, out_dir = docx
    log = install_fake(tmp_path, monkeypatch, "ok")
    result = pdf.convert(d, out_dir)
    assert result.ok and result.path == out_dir / "agreement.pdf"
    assert result.path.read_bytes().startswith(b"%PDF")
    call = json.loads(log.read_text())
    args = call["args"]
    assert args[:2] == ["--headless", "--norestore"]
    assert any(a.startswith("-env:UserInstallation=file://") for a in args)
    assert args[args.index("--convert-to") + 1] == "pdf"
    assert args[-1] == str(d.resolve())
    # HOME and TMPDIR are throwaway directories, not the user's
    assert call["home"] != os.environ.get("HOME") and ".coquill-pdf-" in call["home"]
    assert ".coquill-pdf-" in call["tmpdir"]
    # nothing left but the document and its PDF
    assert sorted(p.name for p in out_dir.iterdir()) == [
        "agreement.docx",
        "agreement.pdf",
    ]


@pytest.mark.req("ENG-14", "D11")
@pytest.mark.parametrize("mode", ["fail", "silent"])
def test_failure_or_no_pdf_is_soft(tmp_path, monkeypatch, docx, mode):
    d, out_dir = docx
    install_fake(tmp_path, monkeypatch, mode)
    result = pdf.convert(d, out_dir)
    assert result.ok is False and result.path is None
    assert "did not produce a PDF" in result.reason
    if mode == "fail":
        assert "could not be loaded" in result.reason
    assert sorted(p.name for p in out_dir.iterdir()) == ["agreement.docx"]


@pytest.mark.req("ENG-14", "D11")
def test_timeout_kills_the_process_group_and_cleans_up(tmp_path, monkeypatch, docx):
    d, out_dir = docx
    install_fake(tmp_path, monkeypatch, "sleep")
    start = time.monotonic()
    result = pdf.convert(d, out_dir, timeout=2)
    elapsed = time.monotonic() - start
    assert result.ok is False and "within 2 s" in result.reason
    assert elapsed < 15  # the child holding the pipes was killed too
    assert sorted(p.name for p in out_dir.iterdir()) == ["agreement.docx"]


@pytest.mark.req("ENG-14")
def test_missing_document_or_folder_is_soft(tmp_path, monkeypatch):
    install_fake(tmp_path, monkeypatch, "ok")
    r = pdf.convert(tmp_path / "none.docx", tmp_path)
    assert r.ok is False and "no document" in r.reason
    d = tmp_path / "a.docx"
    d.write_bytes(b"x")
    r = pdf.convert(d, tmp_path / "missing")
    assert r.ok is False and "does not exist" in r.reason


@pytest.mark.req("ENG-14", "D11")
@pytest.mark.skipif(pdf.find_soffice() is None, reason="LibreOffice not installed")
def test_real_libreoffice_conversion(tmp_path):
    """Runs in CI, where soffice is installed: the real flags convert a
    minimal document and leave only the document and its PDF."""
    import shutil

    src = Path(__file__).resolve().parents[2] / "corpus/word_engineering/file_types"
    d = tmp_path / "p10.docx"
    shutil.copy(src / "p10.docx", d)
    result = pdf.convert(d, tmp_path, timeout=180)
    assert result.ok, result.reason
    assert result.path.read_bytes().startswith(b"%PDF")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["p10.docx", "p10.pdf"]


@pytest.mark.req("ENG-14", "D11")
@pytest.mark.parametrize("mode", ["empty", "html"])
def test_exit_zero_with_an_empty_or_non_pdf_file_is_soft(
    tmp_path, monkeypatch, docx, mode
):
    """Verifier: a 0-byte PDF with exit 0 was taken as success."""
    d, out_dir = docx
    install_fake(tmp_path, monkeypatch, mode)
    result = pdf.convert(d, out_dir)
    assert result.ok is False and result.path is None
    assert "empty or not a PDF" in result.reason
    assert sorted(p.name for p in out_dir.iterdir()) == ["agreement.docx"]
