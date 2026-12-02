"""Helpers for package G's authoring tests (intake, extract, status).

Imported by ``tests/authoring/test_{workspace,intake,extract,brackets}*``;
other packages may use them too. Everything writes under the caller's
``tmp_path``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CORPUS = REPO / "tests" / "corpus"
FORM = HERE / "bracketed_form.docx"
P1 = CORPUS / "spike2" / "precedents" / "p1_helios_grid_baker_finch_signed_2026-04.docx"
P2 = CORPUS / "spike2" / "precedents" / "p2_northlake_calder_signed_2026-09.docx"
DRAFTS = sorted((CORPUS / "spike1" / "drafts").glob("*.docx"))
BONTERMS = CORPUS / "v3_packs" / "Bonterms_Mutual_NDA" / "Bonterms-Mutual-NDA.docx"
#: every corpus document intake and extract must handle
CORPUS_DOCS = [FORM, P1, P2, *DRAFTS, BONTERMS]
NOW = "2026-12-01T10:00:00Z"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "templates").mkdir(parents=True, exist_ok=True)
    return root


def provenance(*files: Path, confirmed_by: str = "Pat Example", turn=None) -> str:
    lines = []
    if turn is not None:
        lines.append(f"turn: {turn}")
    lines.append(f"confirmed_by: {confirmed_by}")
    lines.append("sources:")
    for f in files:
        lines.append(f"  {Path(f).name}:")
        lines.append('    origin: "fictitious test form"')
        lines.append("    licence: null")
        lines.append("    share_scope: firm")
        lines.append(
            '    reuse: {basis: firm_form, quote: "our own form, fine to reuse"}'
        )
    return "\n".join(lines) + "\n!end\n"


def cli(argv: list[str], capsys, *, body: str | None = None, tmp: Path | None = None):
    """Run ``cli.main`` in-process with ``--json``; the body goes through
    ``--in`` (a file outside the inbox, so it is never deleted).
    Returns (exit code, parsed JSON)."""
    from coquill_engine import cli as cli_mod

    args = list(argv)
    if body is not None:
        assert tmp is not None
        n = len(list(tmp.glob("body_*.yaml")))
        f = tmp / f"body_{n}.yaml"
        f.write_text(body, encoding="utf-8")
        args += ["--in", str(f)]
    capsys.readouterr()
    code = cli_mod.main(args + ["--json"])
    out = capsys.readouterr().out
    return code, json.loads(out)


def intake(root: Path, pack: str, sources, capsys, tmp: Path, *, base=None, body=None):
    sources = [Path(s) for s in sources]
    argv = ["author", "intake", pack, "--project", str(root)]
    for s in sources:
        argv += ["--source", str(s)]
    argv += ["--base", str(base or sources[0])]
    return cli(
        argv, capsys, body=body if body is not None else provenance(*sources), tmp=tmp
    )


def extract(root: Path, pack: str, capsys):
    return cli(["author", "extract", f"author/{pack}", "--project", str(root)], capsys)


def status(root: Path, pack: str | None, capsys):
    argv = ["author", "status"] + ([f"author/{pack}"] if pack else [])
    return cli(argv + ["--project", str(root)], capsys)


def load_model(root: Path, pack: str, sid: str):
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import ParagraphModel

    path = root / "authoring" / pack / "extract" / f"{sid}.json"
    return loads(ParagraphModel, path.read_text("utf-8"))


def check_model(model):
    """Invariants every ParagraphModel must hold (ids, run tiling, spans)."""
    import re

    id_re = re.compile(r"^src\d+/(body|header\d*|footer\d*|footnotes|endnotes)/\d{4}$")
    ids = [p.id for p in model.paragraphs]
    assert len(ids) == len(set(ids))
    for p in model.paragraphs:
        assert id_re.match(p.id), p.id
        assert p.id.endswith("/%04d" % p.location.paragraph)
        pos = 0
        for r in p.runs:
            assert r.start == pos and r.end > r.start
            pos = r.end
        assert pos == len(p.text)
        for a, b in zip(p.runs, p.runs[1:]):
            assert a.fmt != b.fmt
        for s in p.signals:
            assert 0 <= s.span[0] <= s.span[1] <= len(p.text)
            assert s.text == p.text[s.span[0] : s.span[1]], (p.id, s)
        for b in p.barriers:
            assert 0 <= b["span"][0] <= b["span"][1] <= len(p.text)
