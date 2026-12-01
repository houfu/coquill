"""WP-B: the lint runner (lint_pack, lint_library) and the `lint` command.

The compiler (WP-A2) is replaced by a fake ``compile_pack`` that returns the
findings and fields a test gives it; ``choose_template`` is the real one.
Packs are built under tmp_path; corpus packs are copied there first.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import shutil
from pathlib import Path

import pytest

from coquill_engine.context import RunContext
from coquill_engine.errors import TemplateInvalid, TemplateNotFound
from coquill_engine.lint import runner
from coquill_engine.lint.registry import make
from coquill_engine.paths import ProjectPaths
from coquill_engine.schema._base import dumps
from coquill_engine.schema.common import FieldType, Severity, SourceLocation, Story
from coquill_engine.schema.compiled import (
    CompiledTemplate,
    FieldSpec,
    OverlayInfo,
    TemplateInfo,
)
from coquill_engine.schema.lint import LintReport
from coquill_engine.schema.response import State

CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def body(par):
    return SourceLocation(part="word/document.xml", story=Story.BODY, paragraph=par)


class FakeCompiler:
    """Per pack name: (findings, field names). Records calls."""

    def __init__(self):
        self.by_pack: dict[str, tuple[list, list[str]]] = {}
        self.calls: list[tuple[str, bool]] = []

    def __call__(self, pack, *, cache_dirs=None, allow_errors=False):
        self.calls.append((pack.name, allow_errors))
        findings, names = self.by_pack.get(pack.name, ([], []))
        return CompiledTemplate(
            schema="coquill.compiled/6",
            engine_version="t",
            cache_key="k",
            pack=pack.name,
            template=TemplateInfo(file=pack.template.name, sha256="t" * 64, size=1),
            overlay=OverlayInfo(
                file=None,
                sha256="o" * 64 if pack.overlay else None,
                schema=None,
                display_name=pack.name,
            ),
            fields={n: FieldSpec(name=n, type=FieldType.TEXT) for n in names},
            findings=list(findings),
        )


@pytest.fixture
def fake(monkeypatch):
    from coquill_engine.template import compiler

    f = FakeCompiler()
    monkeypatch.setattr(compiler, "compile_pack", f)
    return f


def make_pack(root: Path, name: str, files=("t.docx",)) -> Path:
    d = root / name
    d.mkdir(parents=True)
    for fname in files:
        (d / fname).write_bytes(b"PK\x03\x04 not really a docx")
    return d


def copy_invoice(root: Path) -> Path:
    dst = root / "invoice"
    shutil.copytree(CORPUS / "v3_packs" / "invoice", dst)
    return dst


# ---- lint_pack ----------------------------------------------------------------


@pytest.mark.req("ENG-2", "ENG-7")
def test_lint_pack_returns_compiler_findings_sorted(tmp_path, fake):
    d = make_pack(tmp_path, "consulting")
    (d / "coquill.yaml").write_text("coquill: 3\n", encoding="utf-8")
    fake.by_pack["consulting"] = (
        [
            make("NAM003", location=body(9), subject="X", name="X", problem="p"),
            make("OVL002", location=body(5), subject="fee", name="fee"),
            make(
                "TPL013",
                location=body(25),
                subject="payment_method",
                name="payment_method",
                value="check",
                choices="bank_transfer, cheque, crypto",
            ),
            make("OVL002", location=body(1), subject="a", name="a"),
            make("OVL002", location=body(1), subject="a", name="a"),  # duplicate
        ],
        ["fee"],
    )
    report = runner.lint_pack(d)
    assert fake.calls == [("consulting", True)]  # allow_errors: never raises
    assert [(f.code, f.subject) for f in report.findings] == [
        ("TPL013", "payment_method"),
        ("OVL002", "a"),
        ("OVL002", "fee"),
        ("NAM003", "X"),
    ]
    assert "'check'" in report.findings[0].message  # cheque configured, check tested
    assert report.template_sha256 == "t" * 64
    assert report.overlay_sha256 == "o" * 64
    assert [f.code for f in report.errors] == ["TPL013"]


@pytest.mark.req("ENG-9")
def test_v3_invoice_pack_is_refused_without_compiling(tmp_path, fake):
    d = copy_invoice(tmp_path)
    report = runner.lint_pack(d)
    assert fake.calls == []
    (f,) = report.findings
    assert f.code == "PCK003" and f.severity is Severity.ERROR
    assert "invoice.html" in f.message
    assert "CoQuill v4 reads Word templates only" in f.message


@pytest.mark.req("ENG-9", "ENG-7")
def test_pack_layout_error_still_lints_the_overlay(tmp_path, fake):
    d = make_pack(tmp_path, "two", files=("a.docx", "b.docx"))
    (d / "coquill.yaml").write_text("coquill: 3\nfields:\n  a: {when: x}\n")
    report = runner.lint_pack(d)
    assert sorted(f.code for f in report.findings) == ["OVL006", "PCK002"]
    assert report.overlay_sha256 is not None


@pytest.mark.req("ENG-9")
def test_missing_pack_raises_not_found(tmp_path):
    with pytest.raises(TemplateNotFound):
        runner.lint_pack(tmp_path / "nope")


@pytest.mark.req("ENG-2")
def test_compile_pack_raising_with_findings_is_reported(tmp_path, monkeypatch):
    from coquill_engine.template import compiler

    f = make("OVL004", subject="fee", name="fee", declared="date", derived="number")

    def boom(pack, **kw):
        raise TemplateInvalid("drift", details={"findings": [f]})

    monkeypatch.setattr(compiler, "compile_pack", boom)
    d = make_pack(tmp_path, "p")
    report = runner.lint_pack(d)
    assert [x.code for x in report.findings] == ["OVL004"]


# ---- lint_library (AUT-12) ----------------------------------------------------


@pytest.mark.req("AUT-12", "AUT-14", "ENG-9")
def test_lint_library_reports_every_pack_and_cross_library_names(tmp_path, fake):
    lib = tmp_path / "templates"
    make_pack(lib, "nda")
    make_pack(lib, "consulting")
    copy_invoice(lib)
    make_pack(lib / "_examples", "letter")
    (lib / ".coquill").mkdir()
    fake.by_pack["nda"] = ([], ["customer_name", "effective_date"])
    fake.by_pack["consulting"] = ([], ["client_name", "effective_date", "fee"])
    fake.by_pack["letter"] = ([], ["effective_data"])
    reports = runner.lint_library(lib)
    assert [r.pack for r in reports] == ["letter", "consulting", "invoice", "nda"]
    by = {r.pack: r for r in reports}
    assert [f.code for f in by["invoice"].findings] == ["PCK003"]
    pairs = {
        (r.pack, f.data["a"], f.data["b"])
        for r in reports
        for f in r.findings
        if f.code == "NAM002"
    }
    assert pairs == {
        ("consulting", "client_name", "customer_name"),
        ("nda", "customer_name", "client_name"),
        ("letter", "effective_data", "effective_date"),
        ("consulting", "effective_date", "effective_data"),
        ("nda", "effective_date", "effective_data"),
    }
    nam = next(
        f for f in by["consulting"].findings if f.data.get("b") == "customer_name"
    )
    assert nam.data["packs"] == ["nda"]
    # Only the cross-library pass is added: no in-pack naming lint repeated.
    assert all(
        f.data.get("library")
        for r in reports
        for f in r.findings
        if f.code.startswith("NAM")
    )


# ---- the `lint` command --------------------------------------------------------


def ctx_for(root: Path | None) -> RunContext:
    paths = None
    if root is not None:
        paths = ProjectPaths(
            root=root,
            connected=True,
            templates=root / "templates",
            output=root / "output",
            authoring=root / "authoring",
            state=root / ".coquill",
            inbox=root / ".coquill" / "inbox",
            template_search=[root / "templates"],
        )
    return RunContext(
        paths=paths,
        now=dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc),
        stdin=io.BytesIO(b""),
        json=False,
        argv=[],
    )


def run_lint(target, root, all_=False):
    from coquill_engine.commands import lint

    return lint.run(argparse.Namespace(target=target, all=all_), ctx_for(root))


@pytest.mark.req("ENG-9")
def test_lint_command_refuses_v3_invoice_by_name(tmp_path, fake):
    copy_invoice(tmp_path / "templates")
    resp = run_lint("invoice", tmp_path)
    assert resp.state is State.INFO and resp.command == "lint"
    assert resp.exit_code == 9
    assert isinstance(resp.payload, LintReport)
    assert resp.findings == []  # printed once, from the payload
    (f,) = resp.payload.findings
    assert f.code == "PCK003"
    assert "invoice.html" in f.message and "reads Word templates only" in f.message


@pytest.mark.req("ENG-2", "ENG-13")
def test_lint_command_clean_pack_exits_0_and_serialises(tmp_path, fake):
    d = make_pack(tmp_path, "nda")
    fake.by_pack["nda"] = ([make("OVL002", subject="a", name="a")], ["a"])
    resp = run_lint(str(d), None)
    assert resp.exit_code == 0
    assert '"OVL002"' in dumps(resp)


@pytest.mark.req("AUT-12")
def test_lint_command_all(tmp_path, fake):
    lib = tmp_path / "templates"
    make_pack(lib, "nda")
    copy_invoice(lib)
    resp = run_lint("templates", tmp_path, all_=True)
    assert resp.exit_code == 9
    assert [r.pack for r in resp.payload] == ["invoice", "nda"]
    assert [(c.name, c.status) for c in resp.checks] == [
        ("invoice", "error"),
        ("nda", "ok"),
    ]


@pytest.mark.req("ENG-9")
def test_lint_command_unknown_pack(tmp_path):
    with pytest.raises(TemplateNotFound):
        run_lint("nope", tmp_path)


@pytest.mark.req("ENG-9", "ENG-13")
def test_lint_through_cli_text_and_exit_code(tmp_path, fake, monkeypatch, capsys):
    """End to end through cli.main with a path target (no project discovery needed
    beyond what paths.discover provides)."""
    from coquill_engine import cli

    d = copy_invoice(tmp_path)
    monkeypatch.chdir(tmp_path)
    code = cli.main(["lint", str(d), "--project", str(tmp_path)])
    out = capsys.readouterr().out
    if "E_NOT_IMPLEMENTED" in out:
        pytest.fail("paths.discover or protocol.text not built yet: " + out)
    assert code == 9
    assert "PCK003" in out and "invoice.html" in out
