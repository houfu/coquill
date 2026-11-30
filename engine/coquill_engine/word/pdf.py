"""PDF via LibreOffice, soft-failing (ENG-14, D11). Owner: WP-C1. Stdlib only.

Sandbox-safe call: ``soffice --headless --norestore
-env:UserInstallation=file://<tmp> --convert-to pdf --outdir <dir> <docx>``
with HOME set to a temp dir and a timeout. Never raises for a missing or
failing soffice: returns ok=False with a reason (the response then carries a
``handoff: pdf`` line).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from coquill_engine.errors import not_implemented


@dataclass
class PdfResult:
    ok: bool
    path: Path | None = None
    reason: str | None = None
    fonts_substituted: list[str] = field(default_factory=list)


def find_soffice() -> str | None:
    raise not_implemented("find_soffice")


def convert(docx: Path, out_dir: Path, *, timeout: int = 120) -> PdfResult:
    raise not_implemented("pdf.convert")
