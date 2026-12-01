"""Helpers for protocol tests that drive the real CLI in a subprocess.

Builds Word packs with the vendored python-docx, runs ``python -m
coquill_engine`` with ``--project`` in a temp folder, and returns the text and
exit code. Kept apart from tests/replay (package D's) on purpose.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
NOW = "2026-12-01T02:00:00Z"


def docx(path: Path, paragraphs: list[str]) -> Path:
    import docx as _docx

    tpl = VENDOR / "docx" / "templates" / "default.docx"
    doc = _docx.Document(str(tpl))
    for text in paragraphs:
        doc.add_paragraph(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def meta(display: str, docx_path: Path) -> str:
    sha = hashlib.sha256(docx_path.read_bytes()).hexdigest()
    return (
        "coquill: 3\nmeta:\n"
        f"  display_name: {display}\n  status: ready\n"
        f'  approved: {{by: "A. Author", on: 2026-11-30, template_sha256: "{sha}"}}\n'
    )


WORDS = (
    "counterparty",
    "address",
    "purpose",
    "governing",
    "effective",
    "confidential",
    "milestone",
    "arbitration",
    "jurisdiction",
    "liability",
)


def names(n: int = 80, width: int | None = None) -> list[str]:
    out = []
    for i in range(1, n + 1):
        a, b = WORDS[i % len(WORDS)], WORDS[(i * 3 + 1) % len(WORDS)][:6]
        name = f"{a}_{b}_{i:02d}"
        if width:
            name = (name + "_" + "x" * width)[: width - 3] + f"{i:03d}"
        out.append(name)
    return out


def pack(
    templates: Path,
    name: str = "big80",
    *,
    n: int = 80,
    width: int | None = None,
    choices: int = 0,
    list_field: bool = False,
) -> tuple[Path, list[str]]:
    fields = names(n, width)
    paragraphs: list[str] = []
    extra = "fields:\n"
    if choices:  # first, so it is the first question asked
        paragraphs += ["{%p if seat == 'c01' %}", "Seat one.", "{%p endif %}"]
        extra += "  seat:\n    choices:\n" + "".join(
            f'      c{k:02d}: {{label: "Arbitration centre number {k} (regional)", '
            f'help: "Adds the model clause of centre {k} and its schedule of fees"}}\n'
            for k in range(1, choices + 1)
        )
    if list_field:
        paragraphs += [
            "{%p for r in repayments %}",
            "Repayment {{ r.amount }} on {{ r.due_date }} ({{ r.note }})",
            "{%p endfor %}",
        ]
        extra += (
            "  repayments:\n    label: Repayment\n    fields:\n"
            "      amount: {type: money, currency: SGD}\n"
            "      due_date: {type: date}\n"
            "      note: {required: false}\n"
        )
    paragraphs += [f"Clause {i}: {{{{ {f} }}}}." for i, f in enumerate(fields, 1)]
    d = docx(templates / name / f"{name}.docx", paragraphs)
    (templates / name / "coquill.yaml").write_text(
        meta("Big Schedule", d) + (extra if extra != "fields:\n" else ""),
        encoding="utf-8",
    )
    return templates / name, fields


@dataclass
class Out:
    code: int
    text: str

    def lines(self, key: str) -> list[str]:
        return [x for x in self.text.splitlines() if x.startswith(key + ":")]

    @property
    def job(self) -> str:
        first = self.text.splitlines()[0]
        return first.split("job: ", 1)[1].strip() if "job: " in first else ""

    @property
    def next_turn(self) -> int:
        for x in self.text.splitlines():
            if x.startswith("next: !turn "):
                return int(x.split()[2])
        raise AssertionError(self.text)


def run(root: Path, *args: str, body: str = "") -> Out:
    env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
    env.update(
        PYTHONPATH=os.pathsep.join([str(ENGINE), str(VENDOR)]),
        PYTHONDONTWRITEBYTECODE="1",
        COQUILL_NOW=NOW,
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "coquill_engine", *args, "--project", str(root)],
        input=body.encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=root,
        timeout=180,
    )
    assert b"Traceback" not in proc.stderr, proc.stderr.decode()
    return Out(proc.returncode, proc.stdout.decode("utf-8"))


def project(tmp: Path, **kw) -> tuple[Path, list[str]]:
    root = tmp / "project"
    (root / "output").mkdir(parents=True)
    (root / ".coquill").mkdir()
    (root / ".coquill" / "notice.json").write_text(
        '{"role": "lawyer", "at": "2026-12-01T00:00:00Z", "notice_version": "1"}\n'
    )
    _p, fields = pack(root / "templates", **kw)
    return root, fields
