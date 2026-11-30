"""Helpers for the WP-K upgrade-path tests (migrate, adopt, test).

Commands run through the real CLI in a subprocess (``python -m
coquill_engine``), as the skill calls them, with ``COQUILL_NOW`` fixed. Packs
are copied from ``tests/corpus`` into a project under ``tmp_path``; fixtures
are never modified in place.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CORPUS = REPO / "tests" / "corpus"
SPIKE1 = CORPUS / "spike1"
V3 = CORPUS / "v3_packs"
NOW = "2026-12-01T09:30:00Z"

BONTERMS_PROVENANCE = """confirmed_by: A. Reviewer
sources:
  Bonterms-Mutual-NDA.docx:
    origin: Bonterms Mutual NDA (Version 1.0), https://bonterms.com/
    licence: CC BY 4.0
    attribution: "Bonterms Mutual NDA (Version 1.0). (c) 2021. Free to use under CC BY 4.0."
    share_scope: public
    reuse:
      basis: public_licence
      quote: "Free to use under CC BY 4.0."
!end
"""


@dataclass
class Result:
    code: int
    out: str
    err: str
    data: dict | None = None


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "templates").mkdir(parents=True, exist_ok=True)
        (root / "output").mkdir(exist_ok=True)

    def copy_pack(self, src: Path, name: str | None = None, *, drop=()) -> Path:
        dst = self.root / "templates" / (name or src.name)
        shutil.copytree(src, dst)
        for d in drop:
            (dst / d).unlink()
        return dst

    def spike1(self, name: str = "consulting_agreement") -> Path:
        """The spike 1 v3 pack as a v3 user has it: template + config.yaml
        (the analyzer's recorded manifest.yaml is not part of a pack)."""
        d = self.root / "templates" / name
        d.mkdir(parents=True)
        for f in ("consulting_agreement.docx", "config.yaml"):
            shutil.copy(SPIKE1 / "pack" / f, d / f)
        return d

    def cli(self, *argv: str, stdin: str = "") -> Result:
        env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
        env.update(
            PYTHONPATH=os.pathsep.join([str(REPO / "engine"), str(REPO / "vendor")]),
            COQUILL_NOW=NOW,
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "coquill_engine", *argv],
            input=stdin.encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=self.root,
            timeout=300,
        )
        err = proc.stderr.decode("utf-8")
        assert "Traceback" not in err, err
        return Result(proc.returncode, proc.stdout.decode("utf-8"), err)

    def json(self, *argv: str, stdin: str = "") -> Result:
        r = self.cli(*argv, "--json", stdin=stdin)
        r.data = json.loads(r.out)
        return r

    def paths(self):
        from coquill_engine.paths import discover

        return discover(str(self.root))

    def snapshot(self, folder: Path) -> dict[str, bytes]:
        return {
            p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*"))
            if p.is_file()
        }
