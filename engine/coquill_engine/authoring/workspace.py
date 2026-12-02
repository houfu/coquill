"""Workspace lifecycle, stage bookkeeping and provenance (AUT-1, AUT-16). Owner: WP-G.

Re-running a stage marks every later stage ``stale``; ``author status``
reports stages and the next action. Turns use the same idempotency rule as jobs.

As built (for packages H, I, J, K):

* The ``ws`` that authoring functions take is a :class:`WorkspaceHandle`:
  ``.paths`` (ProjectPaths), ``.id`` (``author/<pack>``), ``.dir`` (the
  workspace folder) and ``.record`` (``schema.authoring.Workspace``).
  ``open_workspace`` yields one, locked (lock file ``workspace.json.lock``,
  which ``purge`` expects); ``handle`` gives an unlocked one; ``load``
  returns the plain record, as the stub contract says.
* ``create`` reserves nothing on disk: it returns a handle whose record has a
  ``workspace_created`` event; the caller saves it once under the lock.
* Workspace events are ``schema.job.Event`` objects with workspace kinds
  (:data:`EVENT_KINDS`); ``save`` refuses a log that does not extend the one on
  disk (append-only, as jobs).
* ``mark_stage(ws, stage, "done", inputs_sha256=h)``: when the stage was
  already done with the same ``inputs_sha256`` nothing later changes (an
  identical re-run is idempotent); otherwise every later ``done`` or ``blocked``
  stage becomes ``stale``. ``pending`` stays ``pending``.
* ``require_ready(record, stage)``: every earlier stage must be ``done``
  (a stale stage must be re-run before the next); StateConflict naming the
  stage and the command to run otherwise.
* ``read_yaml_body(ctx, in_file)``: authoring bodies (YAML then a final
  ``!end`` line), read and decoded by ``job.setgrammar`` (same transports
  and rules as ``set``).
* ``check_turn`` / ``record_turn`` / ``next_turn``: the job rule (§9.5) over
  ``Workspace.turns`` (a dict of plain TurnRecord dicts).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from coquill_engine import ENGINE_VERSION, WORKSPACE_SCHEMA
from coquill_engine.errors import (
    GrammarError,
    InputRefused,
    ModeError,
    StateConflict,
    TruncatedInput,
    TurnConflict,
    UsageError,
    WorkspaceNotFound,
)
from coquill_engine.schema.authoring import STAGES, StageState, Workspace
from coquill_engine.schema.job import Event

WORKSPACE_FILE = "workspace.json"

#: Event kinds of the workspace log (separate from the job kinds of §9.4).
EVENT_KINDS = frozenset(
    {
        "workspace_created",
        "source_copied",
        "stage",
        "turn",
        "resumed",
        "provenance",
    }
)

#: The command that runs each stage, for ``author status`` and hints.
STAGE_COMMANDS = {
    "S0": "author intake",
    "S1": "author extract",
    "S2": "author propose",
    "S3": "author decide",
    "S4": "author tag",
    "S5": "author enrich",
    "S6": "author prove",
    "S7": "author freeze",
}
STAGE_NAMES = {
    "S0": "intake",
    "S1": "extract",
    "S2": "propose",
    "S3": "decide",
    "S4": "tag",
    "S5": "enrich",
    "S6": "prove",
    "S7": "freeze",
}
STATUSES = ("pending", "done", "stale", "blocked")


@dataclass
class WorkspaceHandle:
    """What authoring stage functions take as ``ws``."""

    paths: Any
    id: str
    dir: Path
    record: Workspace

    @property
    def file(self) -> Path:
        return self.dir / WORKSPACE_FILE


# --- identity -----------------------------------------------------------------


def workspace_id(pack: str) -> str:
    from coquill_engine.paths import classify_id

    wid = f"author/{pack}"
    if classify_id(wid) != "workspace":
        raise UsageError(
            f"{pack!r} is not a usable pack name",
            hint="use letters, digits, '_', '-' or '.', starting with a letter or digit",
        )
    return wid


def _check_id(wid: str) -> None:
    from coquill_engine.paths import classify_id

    kind = classify_id(wid)
    if kind == "job":
        raise ModeError(
            f"{wid} is a job, not an authoring workspace",
            hint=f"use the interview commands, e.g. `status {wid}`",
        )
    if kind != "workspace":
        raise WorkspaceNotFound(
            f"{wid!r} is not a workspace id",
            hint="workspace ids look like author/<pack>; run `author status` to list them",
        )


def _dir(paths, wid: str) -> Path:
    from coquill_engine.paths import workspace_dir

    return workspace_dir(paths, wid)


# --- events -----------------------------------------------------------------


def append_event(
    record: Workspace, kind: str, *, at: str, turn: int | None = None, **data: Any
) -> Event:
    from coquill_engine.schema._base import to_jsonable

    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown workspace event kind {kind!r}")
    seq = record.events[-1].seq + 1 if record.events else 1
    event = Event(seq=seq, at=at, kind=kind, turn=turn, data=to_jsonable(data))
    record.events.append(event)
    return event


# --- lifecycle ----------------------------------------------------------------


def create(paths, pack: str, *, entry: str = "S0", now: str):
    """New ``authoring/<pack>/``; WorkspaceExists -> StateConflict."""
    if entry not in STAGES:
        raise ValueError(f"entry must be one of {STAGES}, got {entry!r}")
    wid = workspace_id(pack)
    folder = _dir(paths, wid)
    if (folder / WORKSPACE_FILE).exists():
        raise StateConflict(
            f"workspace {wid} already exists",
            hint=f"continue it (`author status {wid}`) or `purge {wid}` to start over",
        )
    stages = {}
    for s in STAGES:
        st = StageState(stage=s)
        if STAGES.index(s) < STAGES.index(entry):
            st.status = "done"
            st.at = now
            st.note = f"not applicable (entered at {entry})"
        stages[s] = st
    record = Workspace(
        schema=WORKSPACE_SCHEMA,
        workspace=wid,
        pack=pack,
        entry=entry,
        created_at=now,
        updated_at=now,
        engine_version=ENGINE_VERSION,
        stages=stages,
    )
    append_event(record, "workspace_created", at=now, workspace=wid, entry=entry)
    return WorkspaceHandle(paths=paths, id=wid, dir=folder, record=record)


def _parse(data: bytes, where: str) -> Workspace:
    from coquill_engine.schema._base import from_jsonable

    try:
        raw = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InputRefused(f"{where} is not a workspace file ({exc})") from None
    if not isinstance(raw, dict) or raw.get("schema") != WORKSPACE_SCHEMA:
        found = raw.get("schema") if isinstance(raw, dict) else None
        raise InputRefused(
            f"{where} is not a CoQuill workspace (schema {found!r}, "
            f"expected {WORKSPACE_SCHEMA!r})"
        )
    try:
        record = from_jsonable(Workspace, raw)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise InputRefused(f"{where} is a damaged workspace file ({exc})") from None
    seqs = [e.seq for e in record.events]
    if seqs != list(range(1, len(seqs) + 1)):
        raise InputRefused(f"{where} is a damaged workspace file (event log order)")
    return record


def load(paths, workspace_id: str):
    """-> schema.authoring.Workspace (ModeError for a job id)."""
    _check_id(workspace_id)
    path = _dir(paths, workspace_id) / WORKSPACE_FILE
    try:
        data = path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        raise WorkspaceNotFound(
            f"no workspace {workspace_id} in {paths.authoring}",
            hint="run `author status` to list workspaces, or `author intake` to start one",
        ) from None
    record = _parse(data, f"{workspace_id}/{WORKSPACE_FILE}")
    if record.workspace != workspace_id:
        raise InputRefused(
            f"{path} holds workspace {record.workspace}, not {workspace_id}"
        )
    return record


def handle(paths, workspace_id: str) -> WorkspaceHandle:
    """Unlocked handle (read-only use: status, H/I/J readers)."""
    record = load(paths, workspace_id)
    return WorkspaceHandle(
        paths=paths, id=workspace_id, dir=_dir(paths, workspace_id), record=record
    )


@contextlib.contextmanager
def open_workspace(
    paths, workspace_id: str, *, command: str
) -> Iterator[WorkspaceHandle]:
    """Locked context manager, as job.store.open_job."""
    from coquill_engine import util

    load(paths, workspace_id)  # NotFound / ModeError before locking
    folder = _dir(paths, workspace_id)
    lock = util.FileLock(folder / WORKSPACE_FILE, command=command)
    with lock:
        ws = handle(paths, workspace_id)
        if lock.broken is not None:
            append_event(
                ws.record,
                "resumed",
                at=util.utc_now_iso(),
                stale_lock=dict(lock.broken),
            )
        yield ws


@contextlib.contextmanager
def lock_new(ws: WorkspaceHandle, *, command: str) -> Iterator[WorkspaceHandle]:
    """Hold the lock of a workspace that ``create`` returned (not yet saved)."""
    from coquill_engine import util

    ws.dir.mkdir(parents=True, exist_ok=True)
    with util.FileLock(ws.file, command=command):
        if ws.file.exists():
            raise StateConflict(
                f"workspace {ws.id} was created by another command meanwhile",
                hint=f"run `author status {ws.id}`",
            )
        yield ws


def save(paths, ws) -> None:
    """Atomic; append-only events."""
    from coquill_engine import util
    from coquill_engine.schema._base import dumps, to_jsonable

    record = ws.record if isinstance(ws, WorkspaceHandle) else ws
    _check_id(record.workspace)
    folder = _dir(paths, record.workspace)
    path = folder / WORKSPACE_FILE
    if path.exists():
        disk = _parse(path.read_bytes(), path.name)
        on_disk, ours = to_jsonable(disk.events), to_jsonable(record.events)
        if ours[: len(on_disk)] != on_disk:
            raise StateConflict(
                f"refusing to save {record.workspace}: its event log does not "
                f"extend the log on disk ({len(ours)} in memory, {len(on_disk)} on disk)",
                hint="the workspace changed since it was loaded; run the command again",
            )
    record.updated_at = util.utc_now_iso()
    util.atomic_write(path, dumps(record).encode("utf-8"))


# --- stages -----------------------------------------------------------------


def mark_stage(
    ws, stage: str, status: str, *, now: str, inputs_sha256: str | None = None
) -> None:
    """Sets the stage; later stages become stale."""
    record = ws.record if isinstance(ws, WorkspaceHandle) else ws
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}")
    if status not in STATUSES:
        raise ValueError(f"unknown stage status {status!r}")
    st = record.stages.setdefault(stage, StageState(stage=stage))
    unchanged = (
        status == "done"
        and st.status == "done"
        and inputs_sha256 is not None
        and st.inputs_sha256 == inputs_sha256
    )
    st.status = status
    st.at = now
    if inputs_sha256 is not None:
        st.inputs_sha256 = inputs_sha256
    staled = []
    if not unchanged:
        for later in STAGES[STAGES.index(stage) + 1 :]:
            ls = record.stages.setdefault(later, StageState(stage=later))
            if ls.status in ("done", "blocked"):
                ls.status = "stale"
                ls.note = f"{stage} was re-run"
                staled.append(later)
    append_event(
        record,
        "stage",
        at=now,
        stage=stage,
        status=status,
        inputs_sha256=inputs_sha256,
        unchanged=unchanged,
        staled=staled,
    )


def stage_reached(record: Workspace) -> str | None:
    """The last stage of the unbroken run of ``done`` stages from S0."""
    reached = None
    for s in STAGES:
        st = record.stages.get(s)
        if st is None or st.status != "done":
            break
        reached = s
    return reached


def next_stage(record: Workspace) -> str | None:
    """The first stage that is not done (pending, stale or blocked); None when
    all are done."""
    for s in STAGES:
        st = record.stages.get(s)
        if st is None or st.status != "done":
            return s
    return None


def next_action(record: Workspace) -> str:
    stage = next_stage(record)
    if stage is None:
        return f"all stages done; `purge {record.workspace}` when no longer needed"
    st = record.stages.get(stage)
    status = st.status if st is not None else "pending"
    cmd = STAGE_COMMANDS[stage]
    target = record.pack if stage == "S0" else record.workspace
    why = {
        "pending": "not run yet",
        "stale": "stale: an earlier stage was re-run",
        "blocked": "blocked: " + (st.note or "see the last report"),
    }[status]
    return f"{stage} {STAGE_NAMES[stage]} ({why}): `{cmd} {target}`"


def require_ready(record: Workspace, stage: str) -> None:
    """Every stage before ``stage`` must be done; StateConflict otherwise."""
    for s in STAGES[: STAGES.index(stage)]:
        st = record.stages.get(s)
        if st is None or st.status != "done":
            status = st.status if st is not None else "pending"
            raise StateConflict(
                f"{stage} needs {s} done first; {s} is {status}",
                hint=f"run `{STAGE_COMMANDS[s]} "
                f"{record.pack if s == 'S0' else record.workspace}`",
                details={"stage": s, "status": status},
            )


def sha256_json(obj: Any) -> str:
    """Hash of a JSON-able value with sorted keys (stage input hashes)."""
    from coquill_engine.schema._base import to_jsonable

    data = json.dumps(
        to_jsonable(obj), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


# --- bodies -----------------------------------------------------------------


def _resolve_in(ctx, in_file: str | None) -> Path | None:
    """``--in`` path as given, else relative to the project root."""
    if not in_file:
        return None
    p = Path(in_file).expanduser()
    if not p.is_absolute() and not p.exists() and ctx.paths is not None:
        q = ctx.paths.root / p
        if q.exists():
            return q
    return p


def read_yaml_body(ctx, in_file: str | None) -> tuple[Any, str]:
    """Read an authoring body: decode (§10.1 rules), require and strip the
    final ``!end`` line, ``yamlio.load`` the rest. Returns (data, body sha256
    over the normalised text). An empty body returns (None, sha). A file in
    the jobless inbox is deleted after a successful parse."""
    from coquill_engine import yamlio
    from coquill_engine.job import setgrammar

    inbox = ctx.paths.inbox if ctx.paths is not None else None
    path = _resolve_in(ctx, in_file)
    raw, _transport = setgrammar.read_body(ctx.stdin, path, inbox=inbox)
    text = setgrammar.decode(raw)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return None, sha
    if lines[-1].strip() != "!end":
        if any(ln.strip() == "!end" for ln in lines):
            raise GrammarError(
                "text after the !end line",
                hint="!end must be the last line of the body",
            )
        raise TruncatedInput(
            "the body does not end with a !end line; nothing was applied",
            hint="end the YAML body with a line holding only !end",
        )
    body = "\n".join(lines[:-1])
    if any(re.fullmatch(r"\s*COQUILL_END\w*\s*", ln) for ln in lines):
        raise GrammarError("a here-document terminator line is inside the body")
    try:
        data = yamlio.load(body) if body.strip() else None
    except Exception as exc:  # yaml.YAMLError: never a traceback
        raise GrammarError(f"the body is not valid YAML: {exc}") from None
    setgrammar.consume_inbox_file(path, inbox)
    return data, sha


def body_turn(data: Any) -> int | None:
    """``turn: n`` from a YAML body (removed from ``data``); None when absent."""
    if not isinstance(data, dict) or "turn" not in data:
        return None
    raw = data.pop("turn")
    if not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]*", raw.strip()):
        raise GrammarError(f"turn must be a positive whole number, got {raw!r}")
    return int(raw.strip())


# --- turns (the job rule, §9.5, over Workspace.turns) -----------------------


def check_turn(record: Workspace, n: int, body_sha256: str) -> dict | None:
    """The stored turn dict when ``(n, sha)`` was seen; None when ``n`` is new;
    TurnConflict when ``n`` was seen with another body."""
    seen = record.turns.get(str(n))
    if seen is None:
        return None
    if seen.get("body_sha256") == body_sha256:
        return seen
    raise TurnConflict(
        f"turn {n} was already used with a different body; nothing was applied",
        hint=f"send this body as turn {next_turn(record)}",
        details={"next_turn": next_turn(record)},
    )


def record_turn(
    record: Workspace,
    n: int,
    body_sha256: str,
    *,
    first_seq: int,
    last_seq: int,
    response: dict,
) -> dict:
    entry = {
        "n": n,
        "body_sha256": body_sha256,
        "first_seq": first_seq,
        "last_seq": last_seq,
        "response": response,
        "undone": False,
    }
    record.turns[str(n)] = entry
    return entry


def next_turn(record: Workspace) -> int:
    return max((int(k) for k in record.turns), default=0) + 1


def replay_response(stored: dict):
    """Rebuild the stored Response with ``replayed=True``."""
    from coquill_engine.schema._base import from_jsonable
    from coquill_engine.schema.authoring import StageReport
    from coquill_engine.schema.response import Response

    resp = from_jsonable(Response, dict(stored["response"]))
    if isinstance(resp.payload, dict):
        try:
            resp.payload = from_jsonable(StageReport, resp.payload)
        except (KeyError, TypeError, ValueError):
            pass
    resp.replayed = True
    return resp


def list_workspaces(paths) -> list[Workspace]:
    """Every loadable workspace under ``authoring/``, sorted by folder name."""
    if paths is None or not paths.authoring.is_dir():
        return []
    out = []
    for name in sorted(os.listdir(paths.authoring)):
        if not (paths.authoring / name / WORKSPACE_FILE).is_file():
            continue
        try:
            out.append(load(paths, f"author/{name}"))
        except (InputRefused, WorkspaceNotFound, UsageError):
            continue
    return out


__all__ = [
    "WorkspaceHandle",
    "WORKSPACE_FILE",
    "EVENT_KINDS",
    "STAGE_COMMANDS",
    "create",
    "load",
    "handle",
    "open_workspace",
    "lock_new",
    "save",
    "mark_stage",
    "stage_reached",
    "next_stage",
    "next_action",
    "require_ready",
    "read_yaml_body",
    "body_turn",
    "check_turn",
    "record_turn",
    "next_turn",
    "replay_response",
    "list_workspaces",
    "sha256_json",
]
