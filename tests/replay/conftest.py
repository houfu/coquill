"""Replay-test kit for the interview commands (WP-D). Opt-in only.

Nothing here is autouse and nothing changes the environment or ``sys.path``
of the test process: tests that want the kit ask for the ``d_kit`` fixture.

The kit drives the real CLI in subprocesses (``python -B -m coquill_engine``
with ``PYTHONPATH=engine:vendor``, the interpreter running pytest, which is
the venv's), one process per engine call, exactly as the skill calls it.
Bodies go on stdin, through a quoted here-document under ``/bin/bash``, or
through an ``--in`` file in the right inbox. Every call is checked for what
must hold of every response:

* text mode: line 1 is ``state: <state>  mode: <mode>`` from the closed sets
  (plus ``  job: <id>``), and the response fits the formatter's own
  estimator: 1,100 tokens for any response (``find`` and ``notice``
  included), ``protocol.budget.TABLE_PAGE_BUDGET`` for a response carrying a
  page of the review table, 400 for a resume card (``status <job>`` without
  ``--table``, ``resume``) (T2);
* ``--json``: the envelope and every value validate against the checked-in
  snapshot ``tests/unit/protocol/snapshots/response_schema.json`` (ENG-13).

Templates are generated into ``tmp_path`` with the vendored python-docx:
``small`` (a gate, a choice with an ``elif``, a boolean gate, a list with a
minimum, an optional field) and ``big80`` (80 fields); ``spike1`` is the
consulting agreement from ``tests/corpus/spike1/pack``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
VENDOR = REPO / "vendor"
SNAPSHOT = REPO / "tests" / "unit" / "protocol" / "snapshots" / "response_schema.json"
SPIKE1 = REPO / "tests" / "corpus" / "spike1" / "pack"
DEFAULT_DOCX = VENDOR / "docx" / "templates" / "default.docx"
NOW = "2026-12-01T01:30:00Z"  # 09:30 in Singapore

STATE_LINE = re.compile(
    r"^state: (collecting|review|done|cancelled|authoring|info|error)"
    r"  mode: (interview|author|admin)(  (job|workspace): \S+)?$"
)
INTERVIEW_BUDGET = 1100
RESUME_CARD_BUDGET = 400


# ------------------------------------------------------------------ templates


def _docx(path: Path, paragraphs: list[str]) -> Path:
    import docx  # vendored python-docx (tests/conftest.py puts vendor/ first)

    doc = docx.Document(str(DEFAULT_DOCX))
    for text in paragraphs:
        doc.add_paragraph(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _meta(display: str, status: str, docx_path: Path, extra: str = "") -> str:
    lines = [
        "coquill: 3",
        "meta:",
        f"  display_name: {display}",
        f"  status: {status}",
    ]
    if status == "ready":
        lines.append(
            f'  approved: {{by: "A. Author", on: 2026-11-30, '
            f'template_sha256: "{_sha(docx_path)}"}}'
        )
    return "\n".join(lines) + "\n" + extra


SMALL_PARAGRAPHS = [
    "Services agreement between {{ client_name }} and {{ provider_name }}.",
    "{%p if governing_law == 'singapore' %}",
    "Disputes go to arbitration seated in {{ seat_city }}.",
    "{%p elif governing_law == 'england' %}",
    "Disputes go to the courts of {{ english_court }}.",
    "{%p else %}",
    "Disputes go to the courts the parties agree.",
    "{%p endif %}",
    "{%p if include_confidentiality %}",
    "Each party keeps the other's information confidential for "
    "{{ confidentiality_years }} years.",
    "{%p endif %}",
    "{%p for m in milestones %}",
    "Milestone: {{ m.title }} due {{ m.due_date }}",
    "{%p endfor %}",
    "The fee is {{ fee }}.",
    "Notes: {{ notes }}",
]

SMALL_FIELDS = """\
  aliases: [services agreement, consultancy agreement]
  description: A short agreement for services with a dispute clause
fields:
  client_name: {label: Client name, ask: "Who is the client?", help: "The client's full legal name, as registered."}
  provider_name: {label: Provider name, ask: "Who provides the services?"}
  governing_law:
    label: Governing law
    ask: "Which law governs the agreement?"
    help: "Decides where disputes are resolved: Singapore means arbitration, England means the English courts."
    choices:
      singapore: {label: Singapore}
      england: {label: England}
  seat_city: {label: Seat city, ask: "Which city is the seat of arbitration?"}
  english_court: {label: English court}
  include_confidentiality: {type: boolean, label: Confidentiality clause, ask: "Include a confidentiality clause?"}
  confidentiality_years: {type: number, label: Confidentiality years}
  fee: {type: money, currency: SGD, label: Fee}
  notes: {required: false, label: Notes}
  milestones:
    label: Milestone
    min_items: 1
    fields:
      title: {label: Title}
      due_date: {type: date, label: Due date}
"""


def small_pack(templates: Path, *, name: str = "small", status: str = "ready") -> Path:
    pack = templates / name
    docx_path = _docx(pack / f"{name}.docx", SMALL_PARAGRAPHS)
    # the description and aliases sit under meta, before fields:
    meta = _meta("Small Services Agreement", status, docx_path)
    (pack / "coquill.yaml").write_text(meta + SMALL_FIELDS, encoding="utf-8")
    return pack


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


def big_names(n: int = 80) -> list[str]:
    out = []
    for i in range(1, n + 1):
        a, b = WORDS[i % len(WORDS)], WORDS[(i * 3 + 1) % len(WORDS)][:6]
        suffix = "_date" if i % 10 == 0 else ("_amount" if i % 10 == 5 else "")
        out.append(f"{a}_{b}_{i:02d}{suffix}")
    return out


def big_value(name: str, i: int) -> str:
    if name.endswith("_date"):
        return f"{i % 27 + 1} March 2027"
    if name.endswith("_amount"):
        return f"{1000 + i}"
    # about 40 characters, like an address line: the review table runs to
    # two pages (protocol.budget: TABLE_ROWS_BUDGET), one extra call (T4a)
    return f"Answer number {i} for the {name.split('_')[0]} clause"


def big_pack(templates: Path, *, name: str = "big80", status: str = "ready") -> Path:
    pack = templates / name
    paragraphs = [f"Clause {i}: {{{{ {n} }}}}." for i, n in enumerate(big_names(), 1)]
    docx_path = _docx(pack / f"{name}.docx", paragraphs)
    extra = "fields:\n" + "".join(
        f"  {n}: {{type: money, currency: SGD}}\n"
        for n in big_names()
        if n.endswith("_amount")
    )
    meta = _meta("Eighty Field Schedule", status, docx_path)
    (pack / "coquill.yaml").write_text(meta + extra, encoding="utf-8")
    return pack


def spike1_pack(templates: Path, *, name: str = "consulting_agreement") -> Path:
    pack = templates / name
    pack.mkdir(parents=True, exist_ok=True)
    shutil.copy(SPIKE1 / "consulting_agreement.docx", pack / f"{name}.docx")
    (pack / "coquill.yaml").write_text(
        "coquill: 3\nmeta:\n  display_name: Consulting Agreement\n  status: draft\n"
        "fields:\n  compensation_amount: {type: money, currency: SGD}\n",
        encoding="utf-8",
    )
    return pack


def spike1_answers(which: str = "answers_merlion_robotics.json") -> dict[str, Any]:
    return json.loads((SPIKE1 / which).read_text(encoding="utf-8"))


BUILDERS = {"small": small_pack, "big80": big_pack, "spike1": spike1_pack}


def project(
    tmp: Path, packs: tuple[str, ...] = ("small",), *, name: str = "project", **kw
) -> Path:
    """A connected project folder: ``templates/<pack>/`` for each pack and an
    empty ``output/``."""
    root = tmp / name
    (root / "output").mkdir(parents=True)
    for p in packs:
        BUILDERS[p](root / "templates", **kw.get(p, {}))
    return root


# --------------------------------------------------------------- JSON schema


def _split(t: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    i = 0
    while i < len(t):
        c = t[i]
        if c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        if depth == 0 and t.startswith(" | ", i):
            parts.append(cur)
            cur = ""
            i += 3
            continue
        cur += c
        i += 1
    parts.append(cur)
    return parts


def _matches(value: Any, t: str, types: dict, where: str, errors: list[str]) -> bool:
    alts = _split(t)
    if len(alts) > 1:
        for alt in alts:
            sub: list[str] = []
            if _matches(value, alt, types, where, sub):
                return True
        errors.append(f"{where}: {value!r:.80} is not {t}")
        return False
    if t == "null":
        ok = value is None
    elif t == "any":
        ok = True
    elif t == "str":
        ok = isinstance(value, str)
    elif t == "bool":
        ok = isinstance(value, bool)
    elif t == "int":
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif t == "float":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif t.startswith("list[") and t.endswith("]"):
        inner = t[5:-1]
        ok = isinstance(value, list) and all(
            _matches(v, inner, types, f"{where}[{k}]", errors)
            for k, v in enumerate(value)
        )
    elif t.startswith("dict[") and t.endswith("]"):
        inner = t[5:-1].split(", ", 1)[1]
        ok = isinstance(value, dict) and all(
            isinstance(k, str) and _matches(v, inner, types, f"{where}.{k}", errors)
            for k, v in value.items()
        )
    elif "{" in t and t.endswith("}"):
        allowed = t[t.index("{") + 1 : -1].split(",")
        ok = value in allowed
    elif t in types:
        spec = types[t]
        ok = isinstance(value, dict) and set(value) == set(spec)
        if ok:
            ok = all(
                _matches(value[k], spec[k], types, f"{where}.{k}", errors) for k in spec
            )
        elif isinstance(value, dict):
            errors.append(f"{where}: keys {sorted(value)} != {sorted(spec)} ({t})")
            return False
    else:
        errors.append(f"{where}: unknown type {t}")
        return False
    if not ok:
        errors.append(f"{where}: {value!r:.80} is not {t}")
    return ok


def validate_json(data: dict, command: str) -> list[str]:
    """Errors of one ``--json`` response against the snapshot (ENG-13).

    The payload must be one of the command's payload classes or null (every
    error response, and a ``status <job> --table N`` page, carries none)."""
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    errors: list[str] = []
    if list(data) != snap["envelope_keys"]:
        errors.append(f"envelope keys {list(data)}")
        return errors
    if data["coquill"] != snap["envelope"]:
        errors.append(f"envelope {data['coquill']}")
    types = snap["types"]
    for key, t in types["Response"].items():
        if key == "payload":
            continue
        _matches(data[key], t, types, key, errors)
    spec = snap["commands"].get(command)
    pt = f"{spec} | null" if spec else "null"
    _matches(data["payload"], pt, types, "payload", errors)
    return errors


# ------------------------------------------------------------------ the runner


@dataclass
class Result:
    argv: list[str]
    code: int
    out: str
    err: str
    data: dict | None = None  # --json
    tokens: int = 0

    @property
    def state(self) -> str:
        if self.data is not None:
            return self.data["state"]
        return self.out.split("\n", 1)[0].split()[1]

    def lines(self, key: str) -> list[str]:
        """Text lines starting with ``key:`` (value part)."""
        p = f"{key}: "
        return [ln[len(p) :] for ln in self.out.splitlines() if ln.startswith(p)]

    def line(self, key: str) -> str | None:
        got = self.lines(key)
        return got[0] if got else None

    @property
    def next_turn(self) -> int | None:
        if self.data is not None:
            f = self.data.get("footer") or {}
            return f.get("next_turn")
        m = re.search(r"^next: !turn (\d+)", self.out, re.M)
        return int(m.group(1)) if m else None

    @property
    def terminator(self) -> str | None:
        if self.data is not None:
            return (self.data.get("footer") or {}).get("terminator")
        m = re.search(r"terminator (COQUILL_END_\w+)", self.out)
        return m.group(1) if m else None

    @property
    def job(self) -> str | None:
        if self.data is not None:
            return self.data["job"]
        m = re.match(r"state: \S+  mode: \S+  job: (\S+)", self.out)
        return m.group(1) if m else None


@dataclass
class Engine:
    """One project root; ``__call__`` runs one engine command."""

    root: Path
    now: str = NOW
    json: bool = False
    calls: list[Result] = field(default_factory=list)
    model_files: list[Path] = field(default_factory=list)
    #: folders put ahead of engine/ and vendor/ (e.g. import blockers)
    first_on_path: list[Path] = field(default_factory=list)

    def env(self, now: str | None = None) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k != "COQUILL_PROJECT"}
        env.update(
            PYTHONPATH=os.pathsep.join(
                [str(p) for p in self.first_on_path] + [str(ENGINE), str(VENDOR)]
            ),
            PYTHONDONTWRITEBYTECODE="1",
            COQUILL_NOW=now or self.now,
        )
        return env

    def __call__(
        self,
        *args: str,
        body: str | None = None,
        via: str = "stdin",
        expect: int | None = 0,
        json: bool | None = None,
        now: str | None = None,
        terminator: str = "COQUILL_END",
        in_name: str = "body.txt",
    ) -> Result:
        as_json = self.json if json is None else json
        argv = [sys.executable, "-B", "-m", "coquill_engine", *args]
        argv += ["--project", str(self.root)]
        if as_json:
            argv.append("--json")
        stdin_bytes: bytes | None = b""
        shell = None
        if body is not None and via == "file":
            box = self.inbox_for(args)
            box.mkdir(parents=True, exist_ok=True)
            path = box / in_name
            path.write_bytes(body.encode("utf-8"))
            self.model_files.append(path)
            argv += ["--in", str(path)]
        elif body is not None and via == "heredoc":
            text = body if body.endswith("\n") else body + "\n"
            shell = (
                "exec "
                + " ".join(shlex.quote(a) for a in argv)
                + f" <<'{terminator}'\n{text}{terminator}\n"
            )
            stdin_bytes = None
        elif body is not None:
            stdin_bytes = body.encode("utf-8")
        if shell is not None:
            proc = subprocess.run(
                ["/bin/bash", "-c", shell],
                capture_output=True,
                env=self.env(now),
                cwd=self.root,
                timeout=180,
            )
        else:
            proc = subprocess.run(
                argv,
                input=stdin_bytes,
                capture_output=True,
                env=self.env(now),
                cwd=self.root,
                timeout=180,
            )
        out = proc.stdout.decode("utf-8")
        err = proc.stderr.decode("utf-8", "replace")
        res = Result(argv=list(args), code=proc.returncode, out=out, err=err)
        self.calls.append(res)
        assert "Traceback" not in err, err
        if as_json:
            res.data = __import__("json").loads(out)
            command = self.command_of(args)
            errors = validate_json(res.data, command)
            assert not errors, (command, errors[:5])
        else:
            check_text(res, args)
        if expect is not None:
            assert res.code == expect, (args, res.code, out, err)
        return res

    @staticmethod
    def command_of(args: tuple[str, ...]) -> str:
        if args and args[0] == "author" and len(args) > 1:
            return f"author {args[1]}"
        return args[0]

    def inbox_for(self, args: tuple[str, ...]) -> Path:
        if args[0] in ("set", "signoff") and len(args) > 1:
            return self.root / "output" / args[1] / "inbox"
        return self.root / ".coquill" / "inbox"


def is_resume_card(args: tuple[str, ...], res: Result) -> bool:
    if res.state == "error" or res.state == "info":
        return False
    if args[0] == "resume":
        return True
    return args[0] == "status" and len(args) > 1 and "--table" not in args


def check_text(res: Result, args: tuple[str, ...]) -> None:
    """What every text response must satisfy (state line, T2 budget)."""
    from coquill_engine.protocol.budget import estimate_tokens

    first = res.out.split("\n", 1)[0]
    assert STATE_LINE.match(first), (args, first)
    res.tokens = estimate_tokens(res.out)
    # every response of these replays, admin ones (find, notice) included; a
    # response carrying a page of the review table has its own bound
    from coquill_engine.protocol.budget import TABLE_PAGE_BUDGET

    if is_resume_card(args, res):
        limit = RESUME_CARD_BUDGET
    elif re.search(r"^review \(.*\) page \d+/\d+:$", res.out, re.M):
        limit = TABLE_PAGE_BUDGET
    else:
        limit = INTERVIEW_BUDGET
    assert res.tokens <= limit, (args, res.tokens, limit, res.out)


def snapshot_tree(root: Path) -> dict[str, str]:
    """Relative path -> sha256 of every file under ``root``."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = _sha(p)
    return out


class Kit:
    """What ``d_kit`` hands a test."""

    NOW = NOW
    Engine = Engine
    docx = staticmethod(_docx)
    sha = staticmethod(_sha)
    Result = Result
    project = staticmethod(project)
    small_pack = staticmethod(small_pack)
    big_pack = staticmethod(big_pack)
    spike1_pack = staticmethod(spike1_pack)
    spike1_answers = staticmethod(spike1_answers)
    big_names = staticmethod(big_names)
    big_value = staticmethod(big_value)
    snapshot_tree = staticmethod(snapshot_tree)
    validate_json = staticmethod(validate_json)


@pytest.fixture
def d_kit() -> type[Kit]:
    return Kit
