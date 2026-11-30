"""PRD §5.2: every response opens with its state, usage errors included
(exit 2, text and --json)."""

from __future__ import annotations

import json

import pytest

from coquill_engine import cli
from coquill_engine.lint.registry import REGISTRY
from coquill_engine.schema.common import Severity


@pytest.mark.req("ENG-13")
@pytest.mark.parametrize(
    "argv, command, mode",
    [
        (["set"], "set", "interview"),
        (["bogus"], "bogus", "admin"),
        (["author"], "author", "author"),
        (["author", "freeze", "author/nda"], "author freeze", "author"),
        ([], "coquill", "admin"),
    ],
)
def test_usage_error_is_a_state_error_response(capsys, argv, command, mode):
    assert cli.main(argv) == 2
    out = capsys.readouterr().out
    first = out.splitlines()[0]
    assert first == f"state: error  mode: {mode}"
    assert "error: E_USAGE: " in out
    assert cli.main(argv + ["--json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["state"] == "error" and data["exit_code"] == 2
    assert data["error"]["code"] == "E_USAGE"
    assert data["command"] == command


@pytest.mark.req("ENG-13")
def test_help_still_exits_zero(capsys):
    assert cli.main(["--help"]) == 0
    assert "usage:" in capsys.readouterr().out


@pytest.mark.req("GEN-5")
def test_pack_not_ready_has_a_code():
    entry = REGISTRY["PCK007"]
    assert entry.severity is Severity.WARNING and "GEN-5" in entry.requirements
