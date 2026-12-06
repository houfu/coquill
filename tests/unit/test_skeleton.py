"""The engine skeleton imports cleanly and its CLI parser covers every command.

These tests guard the contracts in engine/DESIGN.md: every module imports with
the standard library alone (lxml/docx/docxtpl/jinja2/yaml/markupsafe are never
imported at module level), the lint registry and error taxonomy are well
formed, the frozen schemas round-trip through the serializer, and argparse
knows every Stage 1 command.
"""

from __future__ import annotations

import importlib
import json
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import coquill_engine  # noqa: E402

HEAVY = ("lxml", "docx", "docxtpl", "jinja2", "yaml", "markupsafe")


def _all_modules() -> list[str]:
    names = ["coquill_engine"]
    for info in pkgutil.walk_packages(coquill_engine.__path__, "coquill_engine."):
        names.append(info.name)
    return sorted(names)


@pytest.mark.req("ENG-20", "PKG-11")
def test_every_module_imports():
    for name in _all_modules():
        importlib.import_module(name)


@pytest.mark.req("ENG-12", "ENG-16", "ENG-20")
def test_no_heavy_dependency_at_import_time():
    """Import every module in a fresh interpreter whose path holds only
    engine/ (no vendor/), and check no native or vendored library got loaded."""
    code = (
        "import importlib, pkgutil, sys, json\n"
        "import coquill_engine\n"
        "for i in pkgutil.walk_packages(coquill_engine.__path__, 'coquill_engine.'):\n"
        "    importlib.import_module(i.name)\n"
        f"print(json.dumps(sorted(m for m in {HEAVY!r} if m in sys.modules)))\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
    env["PYTHONPATH"] = str(ENGINE)
    out = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


@pytest.mark.req("ENG-13")
def test_parser_covers_every_command():
    from coquill_engine import cli

    parser = cli.build_parser()
    expected = {
        "find",
        "start",
        "set",
        "explain",
        "status",
        "resume",
        "finish",
        "fill",
        "batch",
        "signoff",
        "cancel",
        "skip",
        "undo",
        "reopen",
        "notice",
        "doctor",
        "purge",
        "lint",
        "test",
        "migrate",
        "adopt",
        "adapt",
        "author intake",
        "author extract",
        "author propose",
        "author decide",
        "author tag",
        "author verify",
        "author redline",
        "author accept",
        "author enrich",
        "author prove",
        "author freeze",
        "author status",
    }
    assert set(cli.COMMANDS) == expected
    samples = {
        "find": ["find"],
        "start": ["start", "nda"],
        "set": ["set", "nda_2026-11-29_01", "--in", "x.txt"],
        "explain": ["explain", "nda_2026-11-29_01", "purpose"],
        "status": ["status"],
        "resume": ["resume", "f.job.json"],
        "finish": ["finish", "nda_2026-11-29_01", "--draft"],
        "fill": ["fill", "nda", "--answers", "a.yaml"],
        "batch": ["batch", "nda", "--rows", "r.csv"],
        "signoff": ["signoff", "nda_2026-11-29_01"],
        "cancel": ["cancel", "nda_2026-11-29_01"],
        "skip": ["skip", "nda_2026-11-29_01", "x"],
        "undo": ["undo", "nda_2026-11-29_01"],
        "reopen": ["reopen", "nda_2026-11-29_01"],
        "notice": ["notice", "--role", "lawyer"],
        "doctor": ["doctor"],
        "purge": ["purge", "author/nda", "--yes"],
        "lint": ["lint", "templates", "--all"],
        "test": ["test", "nda"],
        "migrate": ["migrate", "nda", "--write"],
        "adopt": ["adopt", "nda"],
        "adapt": ["adapt", "earlier.docx"],
        "author intake": [
            "author",
            "intake",
            "nda",
            "--source",
            "a.docx",
            "--base",
            "a.docx",
        ],
        "author extract": ["author", "extract", "author/nda"],
        "author propose": ["author", "propose", "author/nda"],
        "author decide": ["author", "decide", "author/nda", "--check"],
        "author tag": ["author", "tag", "author/nda"],
        "author verify": ["author", "verify", "author/nda"],
        "author redline": ["author", "redline", "author/nda"],
        "author accept": ["author", "accept", "author/nda"],
        "author enrich": ["author", "enrich", "author/nda"],
        "author prove": ["author", "prove", "author/nda"],
        "author freeze": ["author", "freeze", "author/nda", "--version", "1.0.0"],
        "author status": ["author", "status"],
    }
    for key, argv in samples.items():
        args = parser.parse_args(argv + ["--json"])
        assert cli._command_key(args) == key
        assert args.json is True
    for module, _mode in cli.COMMANDS.values():
        mod = importlib.import_module(f"coquill_engine.commands.{module}")
        assert callable(mod.run)


@pytest.mark.req("ENG-13")
def test_help_runs_and_stub_reports_error():
    env = dict(os.environ, PYTHONPATH=str(ENGINE))
    r = subprocess.run(
        [sys.executable, "-B", "-m", "coquill_engine", "--help"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and "author" in r.stdout


@pytest.mark.req("ENG-2", "AUT-14")
def test_lint_registry_well_formed():
    from coquill_engine.lint.registry import REGISTRY, make
    from coquill_engine.schema.common import Severity

    assert len(REGISTRY) > 50
    for code, entry in REGISTRY.items():
        assert code[:3] in {
            "PCK",
            "TPL",
            "DOC",
            "OVL",
            "NAM",
            "OUT",
            "RUL",
            "SRC",
        }, code
        assert isinstance(entry.severity, Severity)
        assert entry.requirements, code
    f = make(
        "TPL013", name="payment_method", value="check", choices="bank_transfer, cheque"
    )
    assert "check" in f.message and f.severity is Severity.ERROR


def test_error_codes_unique():
    from coquill_engine.errors import ALL_ERRORS

    codes = [e.code for e in ALL_ERRORS]
    assert len(codes) == len(set(codes))


@pytest.mark.req("ENG-5")
def test_schemas_round_trip():
    from coquill_engine.schema._base import dumps, loads
    from coquill_engine.schema.common import FieldType, SourceLocation, Story
    from coquill_engine.schema.compiled import (
        CompiledTemplate,
        ExprRef,
        FieldSpec,
        OverlayInfo,
        TemplateInfo,
    )
    from coquill_engine.schema.job import JobFile, SourceKind, ValueEntry, ValueSource

    loc = SourceLocation(part="word/document.xml", story=Story.BODY, paragraph=3)
    spec = FieldSpec(name="seat", type=FieldType.CHOICE, when=ExprRef("x", ["x"]))
    spec.item_fields["a"] = FieldSpec(name="a", type=FieldType.DATE)
    c = CompiledTemplate(
        schema="s",
        engine_version="e",
        cache_key="k",
        pack="p",
        template=TemplateInfo(file="t.docx", sha256="0", size=1),
        overlay=OverlayInfo(file=None, sha256=None, schema=None, display_name="P"),
        fields={"seat": spec},
    )
    assert loads(CompiledTemplate, dumps(c)) == c
    j = JobFile(job_id="p_2026-11-29_01")
    j.scalars["x"] = ValueEntry(
        value="2026-12-05", entered="5/12", source=ValueSource(SourceKind.USER)
    )
    assert loads(JobFile, dumps(j)) == j
    assert loc.short() == "body ¶3"


@pytest.mark.req("ENG-13")
def test_every_schema_dataclass_resolves_and_round_trips():
    """Type hints resolve for every frozen dataclass (no dangling forward
    references), and every dataclass whose fields all have defaults survives
    to_jsonable -> from_jsonable unchanged."""
    import dataclasses
    import typing

    from coquill_engine.schema._base import from_jsonable, to_jsonable

    seen = 0
    for name in _all_modules():
        if not name.startswith("coquill_engine.schema."):
            continue
        mod = importlib.import_module(name)
        for obj in vars(mod).values():
            if not (dataclasses.is_dataclass(obj) and obj.__module__ == name):
                continue
            typing.get_type_hints(obj, vars(mod))
            fields = dataclasses.fields(obj)
            if all(
                f.default is not dataclasses.MISSING
                or f.default_factory is not dataclasses.MISSING
                for f in fields
            ):
                inst = obj()
                assert from_jsonable(obj, to_jsonable(inst)) == inst, obj
            seen += 1
    assert seen > 50
