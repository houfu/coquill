"""Helpers for the WP-L command tests (finish, fill, batch, signoff, doctor,
purge).

Commands run through the real CLI in a subprocess (``python -m
coquill_engine``), the way the skill calls them, with ``COQUILL_NOW`` fixed.
Jobs for ``finish`` and ``signoff`` are built in process through the store
and ``job.apply.apply_body`` (package D's ``start``/``set`` are not used here).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parents[3]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
CORPUS = REPO / "tests" / "corpus"
SPIKE1 = CORPUS / "spike1" / "pack"
NOW = "2026-12-01T09:30:00Z"
WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

CA_OVERLAY = (
    "coquill: 3\nfields:\n  compensation_amount: {type: money, currency: SGD}\n"
)


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "templates").mkdir(parents=True, exist_ok=True)
        (root / "output").mkdir(exist_ok=True)

    # -- packs ---------------------------------------------------------------
    def pack(self, name: str, docx: Path | None = None, overlay: str | None = None):
        d = self.root / "templates" / name
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(docx or SPIKE1 / "consulting_agreement.docx", d / f"{name}.docx")
        if overlay is not None:
            (d / "coquill.yaml").write_text(overlay, encoding="utf-8")
        return d

    def consulting(self, overlay: str = CA_OVERLAY, name: str = "consulting_agreement"):
        return self.pack(name, overlay=overlay)

    def simple(self, name: str, paras: list[str], overlay: str | None = None):
        d = self.root / "templates" / name
        d.mkdir(parents=True, exist_ok=True)
        make_docx(d / f"{name}.docx", paras)
        if overlay is not None:
            (d / "coquill.yaml").write_text(overlay, encoding="utf-8")
        return d

    # -- the CLI -------------------------------------------------------------
    def cli(
        self, *argv: str, stdin: str | bytes | None = None, env: dict | None = None
    ):
        e = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
        e.update(
            PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]), COQUILL_NOW=NOW
        )
        e.update(env or {})
        data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "coquill_engine", *argv],
            input=data if data is not None else b"",
            capture_output=True,
            env=e,
            cwd=self.root,
            timeout=180,
        )
        out = proc.stdout.decode("utf-8")
        assert "Traceback" not in proc.stderr.decode("utf-8"), proc.stderr
        return Result(proc.returncode, out, proc.stderr.decode("utf-8"))

    def json(self, *argv: str, **kw):
        r = self.cli(*argv, "--json", **kw)
        r.data = json.loads(r.out)
        return r

    # -- jobs through the store and apply_body -----------------------------------
    def paths(self):
        from coquill_engine.paths import discover

        return discover(str(self.root))

    def job(self, pack: str, body: str, *, review_required: bool | None = None):
        """An interview job holding ``body`` (one ``set`` body with !turn and
        !end), saved. Returns the job id."""
        from coquill_engine.commands.fill import new_unattended_job
        from coquill_engine.job import store
        from coquill_engine.template.compiler import compile_pack
        from coquill_engine.template.pack import load_pack

        paths = self.paths()
        p = load_pack(pack, paths.template_search)
        compiled = compile_pack(p)
        job = new_unattended_job(paths, p, compiled)
        job.unattended = False
        if review_required is not None:
            job.review_required = review_required
        apply(paths, job, compiled, body)
        store.save(paths, job)
        return job.job_id

    def set(self, job_id: str, body: str):
        from coquill_engine.job import store
        from coquill_engine.template.compiler import compile_pack
        from coquill_engine.template.pack import load_pack

        paths = self.paths()
        with store.open_job(paths, job_id, command="set") as job:
            compiled = compile_pack(load_pack(job.pack, paths.template_search))
            apply(paths, job, compiled, body)
            store.save(paths, job)

    def load(self, job_id: str):
        from coquill_engine.job import store

        return store.load(self.paths(), job_id)

    def job_dir(self, job_id: str) -> Path:
        return self.root / "output" / job_id

    def snapshot(self, folder: Path | None = None) -> dict[str, bytes]:
        folder = folder or self.root / "output"
        return {
            p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*"))
            if p.is_file()
        }


def apply(paths, job, compiled, body: str):
    from coquill_engine.job.apply import apply_body
    from coquill_engine.job.setgrammar import parse_body
    from coquill_engine.render.context import today_for

    parsed = parse_body(body, require_turn=True)
    out = apply_body(
        job, compiled, parsed, now=NOW, today=today_for(compiled).isoformat()
    )
    bad = [r for r in out.lines if r.status == "rejected"]
    assert not bad, [(r.path, r.reason) for r in bad]
    return out


class Result:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err
        self.data: dict | None = None

    def lines(self, key: str) -> list[str]:
        return [
            ln[len(key) + 2 :]
            for ln in self.out.splitlines()
            if ln.startswith(key + ": ")
        ]


def make_docx(out: Path, paras: list[str]) -> Path:
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>'
        for p in paras
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WNS}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    with (
        zipfile.ZipFile(SPIKE1 / "consulting_agreement.docx") as zin,
        zipfile.ZipFile(out, "w") as zout,
    ):
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = doc.encode("utf-8")
            zout.writestr(info, data)
    return out


def answers_body(answers: dict, turn: int = 1, source: str = "user") -> str:
    """A set body for a mapping of plain answers (lists of item mappings)."""
    lines = [f"!turn {turn}", f"!from {source}"]
    for name, value in answers.items():
        if isinstance(value, list):
            for row in value:
                first = True
                for attr, v in row.items():
                    idx = "+" if first else "-1"
                    lines.append(f"{name}[{idx}].{attr}: {v}")
                    first = False
        elif isinstance(value, bool):
            word = "yes" if value else "no"
            lines.append(f"!quote {name}: {word}")
            lines.append(f"{name}: {word}")
        else:
            lines.append(f"{name}: {value}")
    lines.append("!end")
    return "\n".join(lines) + "\n"


def merlion(**over) -> dict:
    data = json.loads((SPIKE1 / "answers_merlion_robotics.json").read_text())
    data.update(over)
    return {k: v for k, v in data.items() if v is not None}
