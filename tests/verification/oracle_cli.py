"""Drive the real CLI as the skill does: one subprocess per engine call.

A scratch project lives under ``tmp_path``; packs are built in code with the
vendored python-docx (``tests/conftest.py`` puts ``vendor/`` first on the
path). Nothing here imports the engine: outputs are judged from the text a
call prints and from the job file on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
DEFAULT_DOCX = VENDOR / "docx" / "templates" / "default.docx"
NOW = "2026-12-01T01:30:00Z"
PY = sys.executable


def make_docx(path: Path, paragraphs: list[str]) -> Path:
    import docx

    d = docx.Document(str(DEFAULT_DOCX))
    for t in paragraphs:
        d.add_paragraph(t)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(path))
    return path


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def env(extra: dict | None = None) -> dict:
    e = dict(os.environ)
    e["PYTHONPATH"] = f"{ENGINE}:{VENDOR}"
    e["COQUILL_NOW"] = NOW
    e.pop("PYTHONSTARTUP", None)
    if extra:
        e.update(extra)
    return e


def run(root, args, body=None, raw=None, env_extra=None, timeout=120):
    """(exit code, stdout, stderr). stdin is closed when no body is given."""
    data = (
        raw if raw is not None else (body.encode("utf-8") if body is not None else None)
    )
    p = subprocess.run(
        [PY, "-B", "-m", "coquill_engine", *args, "--project", str(root)],
        input=data,
        stdin=None if data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env(env_extra),
        cwd=str(root),
        timeout=timeout,
    )
    return (
        p.returncode,
        p.stdout.decode("utf-8", "replace"),
        p.stderr.decode("utf-8", "replace"),
    )


def spawn(root, args, env_extra=None):
    return subprocess.Popen(
        [PY, "-B", "-m", "coquill_engine", *args, "--project", str(root)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env(env_extra),
        cwd=str(root),
    )


def est(text: str) -> int:
    """The engine's own size estimate for a response: bytes / 3."""
    return -(-len(text.encode("utf-8")) // 3)


def start(root, pack="loan", body="!end\n", extra=()):
    rc, out, _ = run(root, ["start", pack, *extra], body)
    m = re.search(r"job: (\S+)", out)
    return (m.group(1) if m else None), rc, out


def set_(root, job, body, extra=()):
    rc, out, err = run(root, ["set", job, *extra], body)
    return rc, out


def jobfile(root, job) -> dict:
    return json.loads(
        (Path(root) / "output" / job / f"{job}.job.json").read_text("utf-8")
    )


def job_path(root, job) -> Path:
    return Path(root) / "output" / job / f"{job}.job.json"


def lines(out: str, prefix: str) -> list[str]:
    return [l for l in out.splitlines() if l.startswith(prefix)]


# ------------------------------------------------------------------- packs

LOAN_PARAS = [
    "LOAN AGREEMENT dated {{ agreement_date }} ({{ agreement_date|date('dd/MM/yyyy') }}; ISO {{ agreement_date|iso }})",
    "Between {{ lender_name }} and {{ borrower_name|upper }}.",
    "Principal: {{ principal }} ({{ principal|in_words }}). Plain: {{ principal|money('plain') }}.",
    "Interest and total: {{ total_due }}.",
    "{%p if security_type == 'mortgage' %}",
    "Secured by a mortgage over {{ property_address }}.",
    "{%p elif security_type == 'guarantee' %}",
    "Guaranteed by {{ guarantor_name }}.",
    "{%p else %}",
    "This loan is unsecured.",
    "{%p endif %}",
    "{%p if has_early_repayment %}",
    "Early repayment is allowed after {{ early_months }} {{ early_months|plural('month', 'months') }} with fee {{ early_fee }}.",
    "{%p endif %}",
    "Repayments ({{ instalment_count }} in total):",
    "{%p for r in repayments %}",
    "The {{ loop.index|ordinal }} instalment of {{ r.amount }} is due on {{ r.due_date }}{% if r.note %} ({{ r.note }}){% endif %}.",
    "{%p endfor %}",
    "Repayment date: {{ repayment_date }}.",
    "Special terms: {{ special_terms }}",
    "Contact: {{ lender_email }}",
]

LOAN_OVERLAY = """\
coquill: 3
meta:
  display_name: {display}
  description: A simple loan between two parties with optional security
  aliases: [loan, lending agreement, IOU]
  locale: en-SG
  version: 1.0.0
  status: ready
  approved: {{by: "V. Erifier", on: 2026-11-30, template_sha256: "{sha}"}}
naming: "loan_{{{{ borrower_name|slug }}}}_{{{{ agreement_date|iso }}}}"
review: required
fields:
  agreement_date: {{type: date, label: Agreement date, ask: "What is the date of the agreement?"}}
  lender_name: {{label: Lender, ask: "Who is lending?", help: "Full legal name of the lender."}}
  borrower_name: {{label: Borrower, ask: "Who is borrowing?"}}
  principal: {{type: money, currency: SGD, label: Principal}}
  security_type:
    label: Security
    ask: "How is the loan secured?"
    help: "Decides clause 3."
    choices:
      mortgage: {{label: Mortgage, help: "Adds the property clause"}}
      guarantee: {{label: Personal guarantee}}
      none: {{label: Unsecured}}
  property_address: {{label: Property address}}
  guarantor_name: {{label: Guarantor}}
  has_early_repayment: {{type: boolean, label: Early repayment, ask: "May the borrower repay early?"}}
  early_months: {{type: number, label: Months before early repayment}}
  early_fee: {{type: money, currency: SGD, label: Early repayment fee}}
  repayment_date: {{type: date, label: Repayment date, format: "EEEE, d MMMM yyyy"}}
  special_terms: {{required: false, type: text_block, label: Special terms}}
  lender_email: {{type: email, label: Lender email}}
  repayments:
    label: Instalment
    min_items: 2
    fields:
      amount: {{type: money, currency: SGD, label: Amount}}
      due_date: {{type: date, label: Due date}}
      note: {{required: false, label: Note}}
rules:
  - id: repay_after_start
    check: repayment_date >= agreement_date
    message: "The repayment date cannot be before the agreement date."
    severity: error
    fields: [repayment_date, agreement_date]
  - id: big_loan
    check: principal < 1000000
    message: "Loans of a million or more need partner approval."
    severity: escalate
    fields: [principal]
  - id: small_fee
    check: early_fee < 5000
    when: has_early_repayment
    message: "Early fee looks high."
    severity: warning
{extra_rules}computed:
  instalment_count: "repayments|length"
  total_due: {{expr: "principal * 1.05", type: money}}
"""

#: a complete first message for the loan pack
FULL = """!from user
lender_name: Tan Lending Pte Ltd
borrower_name: Ong Borrower
agreement_date: 2026-12-05
principal: SGD 50,000
!quote security_type: unsecured
security_type: none
!quote has_early_repayment: no early repayment
has_early_repayment: no
repayments[+].amount: 25000
repayments[-1].due_date: 2027-01-31
repayments[+].amount: 25000
repayments[-1].due_date: 2027-02-28
repayment_date: 2027-02-28
lender_email: tan@example.com
"""

EXTRA_LIST_RULE = """  - id: many_instalments
    check: "repayments|length < 3"
    message: "Three or more instalments need credit approval."
    severity: escalate
"""


def new_project(base: Path, name: str = "proj") -> Path:
    root = Path(base) / name
    if root.exists():
        shutil.rmtree(root)
    (root / "output").mkdir(parents=True)
    return root


def loan_pack(root, name="loan", *, extra_rules="", copy_docx_from=None, display=None):
    pack = Path(root) / "templates" / name
    docx = pack / f"{name}.docx"
    if copy_docx_from is not None:
        docx.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(copy_docx_from, docx)
    else:
        make_docx(docx, LOAN_PARAS)
    (pack / "coquill.yaml").write_text(
        LOAN_OVERLAY.format(
            sha=sha(docx),
            extra_rules=extra_rules,
            display=display or "Loan Agreement",
        ),
        encoding="utf-8",
    )
    return pack


def loan_project(base: Path, name="proj", *, role: str | None = "lawyer", **kw) -> Path:
    root = new_project(base, name)
    loan_pack(root, **kw)
    if role:
        run(root, ["notice", "--role", role])
    return root


_WORDS = [
    "counterparty",
    "registered",
    "office",
    "address",
    "governing",
    "jurisdiction",
    "liability",
    "confidential",
    "assignment",
    "effective",
    "termination",
    "indemnity",
]


def big_names(n: int, namelen: int) -> list[str]:
    names = []
    for i in range(1, n + 1):
        nm, k = "", i
        while len(nm) < namelen - 3:
            nm += _WORDS[k % len(_WORDS)] + "_"
            k += 5
        names.append(nm[: namelen - 3].rstrip("_") + f"_{i:02d}")
    return names


def big_project(
    base: Path, name="big", n=80, namelen=22, nopt=0
) -> tuple[Path, list[str]]:
    """n required text fields, plus (nopt > 0) one choice with nopt options."""
    root = new_project(base, name)
    names = big_names(n, namelen)
    paras = [f"Clause {i}: {{{{ {nm} }}}}." for i, nm in enumerate(names, 1)]
    fields = []
    if nopt:
        paras[0:0] = ["{%p if forum == 'opt_01' %}", "One", "{%p endif %}"]
        ch = "\n".join(
            f'      opt_{k:02d}: {{label: "Country or forum number {k}"}}'
            for k in range(nopt)
        )
        fields.append(
            f'  forum:\n    label: Forum\n    ask: "Which forum?"\n    choices:\n{ch}'
        )
    d = make_docx(root / "templates" / "big" / "big.docx", paras)
    (root / "templates" / "big" / "coquill.yaml").write_text(
        "coquill: 3\nmeta:\n  display_name: Big\n  status: ready\n"
        f'  approved: {{by: "V", on: 2026-11-30, template_sha256: "{sha(d)}"}}\n'
        + ("fields:\n" + "\n".join(fields) + "\n" if fields else ""),
        encoding="utf-8",
    )
    run(root, ["notice", "--role", "self"])
    return root, names


def cards_project(base: Path, K: int, name="cards") -> Path:
    """One choice field ``seat`` with K options (labels about 30 characters)."""
    root = new_project(base, name)
    paras = [
        "{%p if seat == 'c00' %}",
        "Seat one.",
        "{%p endif %}",
        "Name {{ person }}",
        "{%p if flag %}",
        "Flagged",
        "{%p endif %}",
    ]
    d = make_docx(root / "templates" / "c" / "c.docx", paras)
    ch = "\n".join(
        f'      c{k:02d}: {{label: "Centre number {k} xxxxxxxxxxxxxx", help: "Adds the model clause of centre {k} and its schedule of fees"}}'
        for k in range(K)
    )
    (root / "templates" / "c" / "coquill.yaml").write_text(
        "coquill: 3\nmeta:\n  display_name: Cards\n  status: ready\n"
        f'  approved: {{by: "V", on: 2026-11-30, template_sha256: "{sha(d)}"}}\n'
        'fields:\n  seat:\n    label: Seat\n    ask: "Which arbitration centre?"\n'
        '    help: "Seat help text."\n    choices:\n'
        + ch
        + "\n  flag: {type: boolean}\n",
        encoding="utf-8",
    )
    run(root, ["notice", "--role", "self"])
    return root


def snapshot(root: Path) -> dict[str, str]:
    """Every file under the project: relative path to content hash."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out
