"""DESIGN.md §1 R3: once the compiled cache exists, the interview runs with
no native library. Every interview command of package D is run with import
blockers for ``lxml``, ``docx`` and ``docxtpl`` first on ``PYTHONPATH``
(an import of any of them fails), after one ordinary ``start`` has compiled
and cached the template."""

from __future__ import annotations

import pytest

BLOCK = 'raise ImportError("blocked by test_d_no_native: {name} must not load")\n'


@pytest.mark.req("GEN-14", "GEN-1")
def test_interview_commands_need_no_native_library_after_the_cache(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    blockers = tmp_path / "blockers"
    for name in ("lxml", "docx", "docxtpl"):
        (blockers / name).mkdir(parents=True)
        (blockers / name / "__init__.py").write_text(BLOCK.format(name=name))
    first = d_kit.Engine(root)
    job = first("start", "small").job  # compiles once, with the reader
    assert (root / "templates" / "small" / ".coquill" / "compiled.json").is_file()

    eng = d_kit.Engine(root, first_on_path=[blockers])
    probe = eng("set", job, body="!turn 2\nclient_name: Baker\n!end\n")
    assert probe.code == 0
    eng("find", body="services agreement\n!end\n")
    eng("notice", "--role", "lawyer")
    second = eng("start", "small", body="!from user\nclient_name: Other\n!end\n").job
    eng("explain", job, "governing_law")
    eng("status")
    eng("status", job)
    eng("status", job, "--table", "1")
    eng("skip", job, "notes")
    eng("undo", job)
    eng("start", "small", "--from-job", job)
    eng("cancel", second)
    for call in eng.calls:
        assert "blocked by test_d_no_native" not in call.out + call.err
