"""ENG-13: every command has a ``--json`` mode with a stable schema.

The schema of the ``coquill.response/1`` envelope and of every command's
payload (DESIGN.md §10.4) is derived from the frozen dataclasses and compared
with the snapshot checked in at ``snapshots/response_schema.json``. Any change
to a response shape fails here. To accept a deliberate change (a schema bump,
agreed with the coordinator), run with ``COQUILL_UPDATE_SNAPSHOTS=1`` and
commit the new snapshot.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import os
import typing
from pathlib import Path

import pytest

from coquill_engine import RESPONSE_SCHEMA, cli
from coquill_engine.protocol.jsonfmt import format_json
from coquill_engine.schema import authoring, lint, response
from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import Response, State

SNAPSHOT = Path(__file__).parent / "snapshots" / "response_schema.json"

#: DESIGN.md §10.4: payload type per command.
PAYLOADS: dict[str, str | None] = {
    "find": "FindResult",
    "start": None,
    "set": None,
    "skip": None,
    "undo": None,
    "cancel": None,
    "reopen": None,
    "explain": "ExplainResult",
    # no job: StatusList; a job: ResumeCard; --table N: null (the page is in
    # Response.review)
    "status": "StatusList | ResumeCard | null",
    "resume": "ResumeCard",
    "finish": None,
    "fill": None,
    "signoff": None,
    "batch": "BatchSummary",
    "doctor": "DoctorReport",
    "lint": "LintReport | list[LintReport]",
    "purge": None,
    "notice": None,
    "migrate": None,
    "test": None,
    "adopt": "StageReport",
    "adapt": "AdaptReport",
}
for _c in cli.COMMANDS:
    if _c.startswith("author "):
        PAYLOADS[_c] = "StageReport"

_MODULES = (response, lint, authoring)


def _type_str(tp: typing.Any) -> str:
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is typing.Union or type(tp).__name__ == "UnionType":
        return " | ".join(_type_str(a) for a in args)
    if origin in (list, tuple):
        return f"list[{_type_str(args[0])}]"
    if origin is dict:
        return f"dict[{_type_str(args[0])}, {_type_str(args[1])}]"
    if tp is type(None):
        return "null"
    if tp is typing.Any:
        return "any"
    if isinstance(tp, type) and issubclass(tp, enum.Enum):
        return f"{tp.__name__}{{{','.join(m.value for m in tp)}}}"
    return getattr(tp, "__name__", str(tp))


def _collect(cls: type, out: dict[str, dict[str, str]]) -> None:
    if cls.__name__ in out:
        return
    mod = typing.get_type_hints(cls, vars(__import__(cls.__module__, fromlist=["x"])))
    out[cls.__name__] = {
        f.name: _type_str(mod[f.name]) for f in dataclasses.fields(cls)
    }
    for f in dataclasses.fields(cls):
        for t in _leaf_types(mod[f.name]):
            if dataclasses.is_dataclass(t):
                _collect(t, out)


def _leaf_types(tp: typing.Any) -> list[typing.Any]:
    args = typing.get_args(tp)
    if args:
        return [x for a in args for x in _leaf_types(a)]
    return [tp]


def _payload_class(name: str) -> type:
    for m in _MODULES:
        if hasattr(m, name):
            return getattr(m, name)
    raise KeyError(name)


def current_schema() -> dict[str, typing.Any]:
    types: dict[str, dict[str, str]] = {}
    _collect(Response, types)
    for spec in PAYLOADS.values():
        if spec:
            for part in spec.replace("list[", "").replace("]", "").split(" | "):
                if part != "null":
                    _collect(_payload_class(part), types)
    return {
        "envelope": RESPONSE_SCHEMA,
        "envelope_keys": ["coquill", "engine"]
        + [f.name for f in dataclasses.fields(Response)],
        "commands": {k: PAYLOADS[k] for k in sorted(PAYLOADS)},
        "types": {k: types[k] for k in sorted(types)},
    }


@pytest.mark.req("ENG-13")
def test_every_command_has_a_payload_entry():
    assert set(PAYLOADS) == set(cli.COMMANDS)


@pytest.mark.req("ENG-13")
def test_response_schema_matches_snapshot():
    now = current_schema()
    if os.environ.get("COQUILL_UPDATE_SNAPSHOTS") == "1":
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(now, indent=1, ensure_ascii=False) + "\n")
    saved = json.loads(SNAPSHOT.read_text())
    assert now == saved, (
        "Response schema changed. If deliberate (and agreed with the coordinator), "
        "bump coquill.response/N and rerun with COQUILL_UPDATE_SNAPSHOTS=1."
    )


@pytest.mark.req("ENG-13")
@pytest.mark.parametrize("command", sorted(PAYLOADS))
def test_json_envelope_per_command(command):
    """Every command's JSON output carries every envelope key, always, and its
    payload (when typed) serialises with exactly the snapshot's keys."""
    spec = PAYLOADS[command]
    payload = None
    if spec:
        cls = _payload_class(spec.split(" | ")[0].replace("list[", "").replace("]", ""))
        payload = _example(cls)
    mode = Mode(cli.COMMANDS[command][1]) if command in cli.COMMANDS else Mode.ADMIN
    resp = Response(State.INFO, mode, command, payload=payload)
    data = json.loads(format_json(resp))
    snap = json.loads(SNAPSHOT.read_text())
    assert list(data) == snap["envelope_keys"]
    assert data["coquill"] == RESPONSE_SCHEMA
    if payload is not None:
        assert sorted(data["payload"]) == sorted(snap["types"][type(payload).__name__])


def _example(cls: type) -> typing.Any:
    """An instance with every required field filled by a dummy of its type."""
    hints = typing.get_type_hints(cls, vars(__import__(cls.__module__, fromlist=["x"])))
    kwargs = {}
    for f in dataclasses.fields(cls):
        if (
            f.default is not dataclasses.MISSING
            or f.default_factory is not dataclasses.MISSING
        ):
            continue
        tp = hints[f.name]
        base = (
            typing.get_args(tp)[0]
            if typing.get_args(tp) and typing.get_origin(tp) is not list
            else tp
        )
        if typing.get_origin(tp) is list:
            kwargs[f.name] = []
        elif base in (int, float):
            kwargs[f.name] = 0
        elif base is bool:
            kwargs[f.name] = False
        elif isinstance(base, type) and issubclass(base, enum.Enum):
            kwargs[f.name] = list(base)[0]
        else:
            kwargs[f.name] = "x"
    return cls(**kwargs)
