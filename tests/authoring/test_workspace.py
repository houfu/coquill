"""Workspace lifecycle, stages, lock, turns and bodies (AUT-1)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

from coquill_engine.authoring import workspace as wsmod  # noqa: E402
from coquill_engine.context import RunContext  # noqa: E402
from coquill_engine.errors import (  # noqa: E402
    GrammarError,
    LockedError,
    ModeError,
    StateConflict,
    TruncatedInput,
    TurnConflict,
    WorkspaceNotFound,
)
from coquill_engine.paths import discover  # noqa: E402

NOW = "2026-12-01T10:00:00Z"


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", NOW)
    (tmp_path / "templates").mkdir()
    return discover(str(tmp_path))


def new(paths, pack="NDA"):
    ws = wsmod.create(paths, pack, now=NOW)
    with wsmod.lock_new(ws, command="test"):
        wsmod.save(paths, ws)
    return ws


@pytest.mark.req("AUT-1")
def test_create_load_and_identity(paths):
    ws = new(paths)
    assert ws.id == "author/NDA" and ws.dir == paths.authoring / "NDA"
    rec = wsmod.load(paths, "author/NDA")
    assert rec.workspace == "author/NDA" and rec.entry == "S0"
    assert [rec.stages[s].status for s in rec.stages] == ["pending"] * 8
    assert rec.events[0].kind == "workspace_created"
    with pytest.raises(StateConflict):
        wsmod.create(paths, "NDA", now=NOW)
    with pytest.raises(ModeError):
        wsmod.load(paths, "nda_2026-11-29_01")
    with pytest.raises(WorkspaceNotFound):
        wsmod.load(paths, "author/Missing")


@pytest.mark.req("AUT-1")
def test_entry_s5_marks_earlier_stages_not_applicable(paths):
    ws = wsmod.create(paths, "Adopted", entry="S5", now=NOW)
    assert [ws.record.stages[s].status for s in ("S0", "S4", "S5")] == [
        "done",
        "done",
        "pending",
    ]
    assert wsmod.next_stage(ws.record) == "S5"


@pytest.mark.req("AUT-1")
def test_rerun_marks_later_stages_stale_unless_inputs_unchanged(paths):
    ws = new(paths)
    rec = ws.record
    for s in ("S0", "S1", "S2"):
        wsmod.mark_stage(rec, s, "done", now=NOW, inputs_sha256=s)
    assert wsmod.stage_reached(rec) == "S2" and wsmod.next_stage(rec) == "S3"
    # identical re-run: nothing later changes
    wsmod.mark_stage(rec, "S1", "done", now=NOW, inputs_sha256="S1")
    assert rec.stages["S2"].status == "done"
    # changed inputs: every later done stage is stale, pending stays pending
    wsmod.mark_stage(rec, "S1", "done", now=NOW, inputs_sha256="S1-changed")
    assert rec.stages["S2"].status == "stale" and rec.stages["S3"].status == "pending"
    assert wsmod.next_stage(rec) == "S2"
    assert "stale" in wsmod.next_action(
        rec
    ) and "author propose author/NDA" in wsmod.next_action(rec)
    with pytest.raises(StateConflict) as err:
        wsmod.require_ready(rec, "S3")
    assert "S2" in err.value.message
    wsmod.require_ready(rec, "S2")


@pytest.mark.req("AUT-1")
def test_save_is_append_only(paths):
    new(paths)
    with wsmod.open_workspace(paths, "author/NDA", command="a") as ws:
        wsmod.mark_stage(ws, "S0", "done", now=NOW)
        wsmod.save(paths, ws)
    stale = wsmod.load(paths, "author/NDA")
    stale.events = stale.events[:1]
    with pytest.raises(StateConflict):
        wsmod.save(paths, stale)


@pytest.mark.req("AUT-1")
def test_lock_is_workspace_json_lock(paths):
    new(paths)
    with wsmod.open_workspace(paths, "author/NDA", command="first"):
        assert (paths.authoring / "NDA" / "workspace.json.lock").exists()
        with pytest.raises(LockedError):
            with wsmod.open_workspace(paths, "author/NDA", command="second"):
                pass
    assert not (paths.authoring / "NDA" / "workspace.json.lock").exists()


@pytest.mark.req("AUT-1")
def test_turn_rule(paths):
    ws = new(paths)
    rec = ws.record
    assert wsmod.check_turn(rec, 1, "aaa") is None
    wsmod.record_turn(rec, 1, "aaa", first_seq=1, last_seq=1, response={"x": 1})
    assert wsmod.check_turn(rec, 1, "aaa")["response"] == {"x": 1}
    with pytest.raises(TurnConflict) as err:
        wsmod.check_turn(rec, 1, "bbb")
    assert err.value.details["next_turn"] == 2
    assert wsmod.next_turn(rec) == 2


def ctx_for(paths, body: bytes):
    import datetime as dt

    return RunContext(
        paths=paths,
        now=dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc),
        stdin=io.BytesIO(body),
        json=True,
        argv=[],
    )


@pytest.mark.req("AUT-1")
def test_yaml_body_rules(paths, tmp_path):
    data, sha = wsmod.read_yaml_body(ctx_for(paths, b"turn: 3\nname: No\n!end\n"), None)
    assert data == {"turn": "3", "name": "No"}  # strings first (yamlio)
    assert wsmod.body_turn(data) == 3 and data == {"name": "No"}
    data2, sha2 = wsmod.read_yaml_body(
        ctx_for(paths, b"\xef\xbb\xbfturn: 3\r\nname: No\r\n!end\r\n"), None
    )
    assert (data2, sha2) == ({"turn": "3", "name": "No"}, sha)
    with pytest.raises(TruncatedInput):
        wsmod.read_yaml_body(ctx_for(paths, b"name: x\n"), None)
    with pytest.raises(GrammarError):
        wsmod.read_yaml_body(ctx_for(paths, b"!end\nname: x\n"), None)
    with pytest.raises(GrammarError):
        wsmod.read_yaml_body(ctx_for(paths, b"name: [unclosed\n!end\n"), None)
    assert wsmod.read_yaml_body(ctx_for(paths, b""), None)[0] is None
    # an --in file in the jobless inbox is consumed; elsewhere it is kept
    paths.inbox.mkdir(parents=True)
    inbox_file = paths.inbox / "b.yaml"
    inbox_file.write_text("a: b\n!end\n")
    assert wsmod.read_yaml_body(ctx_for(paths, b""), str(inbox_file))[0] == {"a": "b"}
    assert not inbox_file.exists()
    outside = tmp_path / "keep.yaml"
    outside.write_text("a: b\n!end\n")
    wsmod.read_yaml_body(ctx_for(paths, b""), str(outside))
    assert outside.exists()


@pytest.mark.req("AUT-1")
def test_workspace_file_is_plain_json(paths):
    new(paths)
    raw = json.loads((paths.authoring / "NDA" / "workspace.json").read_text())
    assert raw["schema"] == "coquill.workspace/1" and raw["workspace"] == "author/NDA"


@pytest.mark.req("AUT-1")
def test_purge_respects_the_workspace_lock(paths):
    from coquill_engine.job import store

    new(paths)
    with wsmod.open_workspace(paths, "author/NDA", command="busy"):
        with pytest.raises(LockedError):
            store.purge(paths, "author/NDA", dry_run=False)
    removed = store.purge(paths, "author/NDA", dry_run=False)
    assert paths.authoring / "NDA" / "workspace.json" in removed
    assert not (paths.authoring / "NDA").exists()
