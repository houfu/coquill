"""PDF via LibreOffice, soft-failing (ENG-14, D11). Owner: WP-C1. Stdlib only.

Sandbox-safe call: ``soffice --headless --norestore
-env:UserInstallation=file://<tmp> --convert-to pdf --outdir <dir> <docx>``
with HOME set to a temp dir and a timeout. Never raises for a missing or
failing soffice: returns ok=False with a reason (the response then carries a
``handoff: pdf`` line).

The throwaway profile and HOME follow the pattern of Anthropic's docx skill
helper (``scripts/office/soffice.py``): a non-root sandbox cannot bootstrap
LibreOffice's default profile. Its LD_PRELOAD socket shim is native code and
is not reproduced; where sockets are blocked the conversion fails softly.
Everything soffice writes goes into a scratch directory inside ``out_dir``,
which is removed whatever happens, so a failure leaves no files behind.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

#: Places LibreOffice installs itself when it is not on PATH (patchable).
FALLBACK_LOCATIONS: tuple[str, ...] = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/lib/libreoffice/program/soffice",
    "/opt/libreoffice/program/soffice",
    "/snap/bin/libreoffice",
)


@dataclass
class PdfResult:
    ok: bool
    path: Path | None = None
    reason: str | None = None
    fonts_substituted: list[str] = field(default_factory=list)


def find_soffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in FALLBACK_LOCATIONS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _kill(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _tail(data: bytes) -> str:
    text = data.decode("utf-8", "replace").strip().splitlines()
    return text[-1][:200] if text else ""


def convert(docx: Path, out_dir: Path, *, timeout: int = 120) -> PdfResult:
    """Convert ``docx`` to ``out_dir/<stem>.pdf``. Never raises."""
    try:
        return _convert(Path(docx), Path(out_dir), timeout)
    except Exception as exc:  # noqa: BLE001 - soft failure for every cause
        return PdfResult(ok=False, reason=f"PDF conversion failed: {exc}")


def _convert(docx: Path, out_dir: Path, timeout: int) -> PdfResult:
    exe = find_soffice()
    if exe is None:
        return PdfResult(ok=False, reason="LibreOffice (soffice) is not installed here")
    if not docx.is_file():
        return PdfResult(ok=False, reason=f"no document to convert at {docx}")
    if not out_dir.is_dir():
        return PdfResult(ok=False, reason=f"output folder {out_dir} does not exist")
    target = out_dir / (docx.stem + ".pdf")
    work = Path(tempfile.mkdtemp(prefix=".coquill-pdf-", dir=out_dir))
    try:
        profile, home, conv, tmp = (work / n for n in ("profile", "home", "out", "tmp"))
        for d in (profile, home, conv, tmp):
            d.mkdir()
        cmd = [
            exe,
            "--headless",
            "--norestore",
            "--nologo",
            "--nodefault",
            "--nolockcheck",
            f"-env:UserInstallation={profile.resolve().as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(conv.resolve()),
            str(docx.resolve()),
        ]
        env = dict(os.environ, HOME=str(home), TMPDIR=str(tmp))
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=str(work),
                start_new_session=(os.name == "posix"),
            )
        except OSError as exc:
            return PdfResult(ok=False, reason=f"LibreOffice could not start: {exc}")
        try:
            _out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(proc)
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover
                pass
            return PdfResult(
                ok=False, reason=f"LibreOffice did not finish within {timeout} s"
            )
        produced = conv / (docx.stem + ".pdf")
        if proc.returncode != 0 or not produced.is_file():
            detail = _tail(err)
            return PdfResult(
                ok=False,
                reason=(
                    f"LibreOffice did not produce a PDF (exit {proc.returncode})"
                    + (f": {detail}" if detail else "")
                ),
            )
        with open(produced, "rb") as fh:
            head = fh.read(5)
        if head != b"%PDF-":
            return PdfResult(
                ok=False,
                reason="LibreOffice reported success but the PDF is empty or not "
                "a PDF",
            )
        os.replace(produced, target)
        return PdfResult(ok=True, path=target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
