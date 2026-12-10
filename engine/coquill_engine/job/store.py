"""Job file persistence (ENG-5, ENG-19, GEN-14). Owner: WP-E. Stdlib only.

* ``create`` picks the id ``<pack>_<YYYY-MM-DD>_<NN>`` (NN = next free, 2+
  digits, scanning ``output/``), a random ``job_uid`` and the terminator.
* ``open_job`` locks (``util.FileLock``), removes the temp files a killed
  command left (``clear_leftovers``) and loads; ``save`` checks the event
  log of the in-memory job starts with the on-disk log (append-only), bumps
  ``updated_at`` and writes atomically.
* ``import_job_file`` (``resume <file>``) copies an attached job file into
  ``output/<job_id>/`` (refusing to overwrite a job with a longer log).

As built (for the command packages):

* ``create`` reserves the id by creating ``output/<job_id>/`` with an
  exclusive ``mkdir`` and returns the job in memory with a ``job_created``
  event (data: ``job_id``, ``job_uid``, ``pack``). It neither writes the job
  file nor locks: the caller fills it in and calls ``save`` (wrap the call
  in ``util.FileLock(paths.job_file(...))`` if it needs the lock). ``start``
  saves once; ``fill`` saves before its render and after it (DESIGN.md §9.8).
* ``save`` also refuses a job whose ``job_uid`` differs from the file on disk.
* A job file that is not valid JSON, not a ``coquill.job/1`` file or not of
  the expected shape raises ``InputRefused`` (exit 5); never a traceback.
* ``import_job_file`` refuses a file whose ``job_uid`` differs from a job of the
  same id already in ``output/`` (without a folder every session numbers from
  ``_01``, so ids collide across sessions); for the same uid it keeps whichever
  log is longer and refuses a file whose log diverges from the one on disk.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Iterator

from coquill_engine import ENGINE_VERSION, JOB_SCHEMA, util
from coquill_engine.errors import (
    FileMissing,
    InputRefused,
    JobNotFound,
    ModeError,
    StateConflict,
    UsageError,
    WorkspaceNotFound,
)
from coquill_engine.job import events
from coquill_engine.paths import (
    ProjectPaths,
    classify_id,
    job_dir,
    job_file,
    pack_slug,
    workspace_dir,
)
from coquill_engine.schema._base import dumps, from_jsonable, to_jsonable
from coquill_engine.schema.job import JobFile, JobStatus

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
WORKSPACE_FILE = "workspace.json"


# --- identity -----------------------------------------------------------------


def _terminator(job_uid: str) -> str:
    return "COQUILL_END_" + base64.b32encode(bytes.fromhex(job_uid)).decode()[:4]


def _check_job_id(job_id: str) -> None:
    kind = classify_id(job_id)
    if kind == "workspace":
        raise ModeError(
            f"{job_id} is an authoring workspace, not a job",
            hint=f"use the author commands, e.g. `author status {job_id}`",
        )
    if kind != "job":
        raise JobNotFound(
            f"{job_id!r} is not a job id",
            hint="job ids look like nda_2026-11-29_01; run `status` to list jobs",
        )


def create(paths: ProjectPaths, *, pack: str, today: str) -> JobFile:
    if not _DATE_RE.fullmatch(today):
        raise ValueError(f"today must be YYYY-MM-DD, got {today!r}")
    prefix = f"{pack_slug(pack)}_{today}_"
    paths.output.mkdir(parents=True, exist_ok=True)
    taken = [
        int(m.group(1))
        for name in sorted(os.listdir(paths.output))
        if (m := re.fullmatch(re.escape(prefix) + r"(\d{2,})", name))
    ]
    n = max(taken, default=0) + 1
    while True:
        job_id = f"{prefix}{n:02d}"
        try:
            os.mkdir(job_dir(paths, job_id))
            break
        except FileExistsError:
            n += 1
    uid = secrets.token_hex(16)
    now = util.utc_now_iso()
    job = JobFile(
        job_id=job_id,
        job_uid=uid,
        terminator=_terminator(uid),
        pack=pack,
        engine_version=ENGINE_VERSION,
        created_at=now,
        updated_at=now,
    )
    events.append(job, "job_created", at=now, job_id=job_id, job_uid=uid, pack=pack)
    return job


# --- reading ------------------------------------------------------------------


def _parse(data: bytes, where: str) -> JobFile:
    """Bytes -> JobFile, or InputRefused naming what is wrong."""
    try:
        from coquill_engine import yamlio

        raw = yamlio.load_json(data.decode("utf-8-sig"), where=where)
    except (UnicodeDecodeError, ValueError) as exc:
        raise InputRefused(
            f"{where} is not a CoQuill job file (not valid JSON: {exc})"
        ) from None
    if not isinstance(raw, dict) or raw.get("schema") != JOB_SCHEMA:
        found = raw.get("schema") if isinstance(raw, dict) else None
        raise InputRefused(
            f"{where} is not a CoQuill job file (schema {found!r}, "
            f"expected {JOB_SCHEMA!r})"
        )
    try:
        job = from_jsonable(JobFile, raw)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise InputRefused(f"{where} is a damaged job file ({exc})") from None
    if classify_id(job.job_id) != "job" or not re.fullmatch(
        r"[0-9a-f]{32}", job.job_uid or ""
    ):
        raise InputRefused(f"{where} is a damaged job file (bad job_id or job_uid)")
    if not all(re.fullmatch(r"[1-9][0-9]*", k) for k in job.turns):
        raise InputRefused(f"{where} is a damaged job file (bad turn number)")
    seqs = [e.seq for e in job.events]
    if seqs != list(range(1, len(seqs) + 1)):
        raise InputRefused(f"{where} is a damaged job file (event log out of order)")
    return job


def load(paths: ProjectPaths, job_id: str) -> JobFile:
    """Read without locking (status, explain). JobNotFound / ModeError."""
    _check_job_id(job_id)
    path = job_file(paths, job_id)
    try:
        data = path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        raise JobNotFound(
            f"no job {job_id} in {paths.output}",
            hint="run `status` to list jobs, or `resume <job file>` to attach one",
        ) from None
    job = _parse(data, path.name)
    if job.job_id != job_id:
        raise InputRefused(f"{path.name} holds job {job.job_id}, not {job_id}")
    return job


@contextlib.contextmanager
def open_job(paths: ProjectPaths, job_id: str, *, command: str) -> Iterator[JobFile]:
    """Context manager yielding a locked JobFile; the caller calls ``save``.

    A stale lock that had to be broken is recorded as a ``resumed`` event (data
    ``stale_lock``: the old lock's contents), saved with the caller's save."""
    load(paths, job_id)  # JobNotFound / ModeError before touching the folder
    lock = util.FileLock(job_file(paths, job_id), command=command)
    with lock:
        clear_leftovers(paths, job_id)
        job = load(paths, job_id)
        if lock.broken is not None:
            events.append(
                job, "resumed", at=util.utc_now_iso(), stale_lock=dict(lock.broken)
            )
        yield job


#: Files in a job folder that are written only by a command holding the job's
#: lock, besides the job file itself (``render.record.write_record``).
_RECORD_FILES = ("record.md", "record.json")


def clear_leftovers(paths: ProjectPaths, job_id: str) -> list[str]:
    """Remove the temp files a killed command left in the job folder. Call
    with the job's lock held. Returns the names removed (DESIGN.md §9.8).

    A kill between writing a temp file and renaming it leaves
    ``<file>.tmp-<pid>-<8 hex>``; for the job file and the record that is a
    copy of the answers. Removed, by exact name only and directly in the
    folder:

    * temp files of the job file and of ``record.md`` / ``record.json``: every
      writer of those holds the job's lock, so with the lock held none can
      still be in use;
    * temp files of the lock, which a command still waiting for the lock may
      own, only when ``util.writer_gone`` says their writer is gone.

    Everything else stays, including temp files of the compiled-template cache
    (commands that take no lock write it) and any file of the user's; ``purge``
    removes the folder whole. Nothing is logged: the names carry a pid and
    random digits, and a ``resumed`` event already marks the kill. A file that
    cannot be removed is left; this never fails the command."""
    folder = job_dir(paths, job_id)
    state = job_file(paths, job_id).name
    locked = (state, *_RECORD_FILES)
    removed: list[str] = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return removed
    for name in names:
        found = util.temp_file_of(name)
        if found is None:
            continue
        target, pid = found
        path = folder / name
        try:
            if path.is_symlink() or not path.is_file():
                continue
            if target == f"{state}.lock":
                if not util.writer_gone(path, pid):
                    continue
            elif target not in locked:
                continue
            path.unlink()
        except OSError:
            continue
        removed.append(name)
    return removed


def _event_dicts(job: JobFile) -> list:
    return to_jsonable(job.events)


def save(paths: ProjectPaths, job: JobFile) -> Path:
    """Write the job atomically. StateConflict (nothing written) when the
    in-memory event log does not extend the log on disk, or the file on disk
    belongs to another job (different ``job_uid``)."""
    _check_job_id(job.job_id)
    path = job_file(paths, job.job_id)
    if path.exists():
        disk = _parse(path.read_bytes(), path.name)
        if disk.job_uid != job.job_uid:
            raise StateConflict(
                f"refusing to save: {path.name} belongs to another job "
                f"(uid {disk.job_uid[:8]}…, this job {job.job_uid[:8]}…)"
            )
        on_disk, ours = _event_dicts(disk), _event_dicts(job)
        if ours[: len(on_disk)] != on_disk:
            raise StateConflict(
                f"refusing to save {job.job_id}: its event log does not extend the "
                f"log on disk ({len(ours)} events in memory, {len(on_disk)} on disk)",
                hint="the job changed since it was loaded; load it again",
            )
    job.updated_at = util.utc_now_iso()
    util.atomic_write(path, dumps(job).encode("utf-8"))
    return path


def list_jobs(paths: ProjectPaths) -> list[JobFile]:
    """Every loadable job in ``output/``, sorted by id. Folders without a job
    file (a ``create`` that never saved) and damaged files are left out."""
    if not paths.output.is_dir():
        return []
    jobs = []
    for name in sorted(os.listdir(paths.output)):
        if classify_id(name) != "job" or not job_file(paths, name).is_file():
            continue
        try:
            jobs.append(load(paths, name))
        except InputRefused:
            continue
    return jobs


def find_replayable_start(paths: ProjectPaths, fingerprint: str) -> JobFile | None:
    """A job whose ``start_fingerprint`` matches, whose only turn is the start
    turn, and which is collecting: a retried ``start`` returns it (DESIGN.md §9.5).
    If several match, the latest created (then highest id) wins."""
    if not fingerprint:
        return None
    found = [
        job
        for job in list_jobs(paths)
        if job.start_fingerprint == fingerprint
        and job.status == JobStatus.COLLECTING
        and all(int(k) <= 1 for k in job.turns)
    ]
    if not found:
        return None
    return max(found, key=lambda j: (j.created_at, j.job_id))


# --- import (resume <file>) ---------------------------------------------------


def import_job_file(paths: ProjectPaths, file: Path) -> JobFile:
    """Copy an attached job file into ``output/<job_id>/`` and return the job.

    Refused (InputRefused, nothing written): not a job file; a job of the same
    id with another ``job_uid`` is already there; the job there has a longer
    log, or a log the attached file does not extend. An attached file whose
    log equals the folder's is a no-op (the folder's copy is returned)."""
    file = Path(file)
    try:
        data = file.read_bytes()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        raise FileMissing(f"no file {file}") from None
    job = _parse(data, file.name)
    target = job_file(paths, job.job_id)
    if target.exists() and target.resolve() == file.resolve():
        return job
    target.parent.mkdir(parents=True, exist_ok=True)
    with util.FileLock(target, command="resume"):
        clear_leftovers(paths, job.job_id)
        if target.exists():
            here = _parse(target.read_bytes(), target.name)
            if here.job_uid != job.job_uid:
                raise InputRefused(
                    f"{file.name} is a different job from {job.job_id} already in "
                    "this folder (same id, different job)",
                    hint="purge or rename the folder's job before attaching this file",
                    details={"job_id": job.job_id},
                )
            mine, theirs = _event_dicts(here), _event_dicts(job)
            if len(mine) > len(theirs):
                raise InputRefused(
                    f"the folder's copy of {job.job_id} is newer than {file.name} "
                    f"({len(mine)} events against {len(theirs)})",
                    hint=f"continue with the folder's copy: `status {job.job_id}`",
                )
            if theirs[: len(mine)] != mine:
                raise InputRefused(
                    f"{file.name} and the folder's copy of {job.job_id} have "
                    "diverged; neither extends the other"
                )
            if theirs == mine:
                return here
        util.atomic_write(target, data)
    return job


# --- purge (ENG-21) -----------------------------------------------------------


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _files_under(folder: Path) -> list[Path]:
    found = [folder]
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        for name in sorted(dirnames + filenames):
            found.append(Path(dirpath) / name)
    return sorted(found)


def _killed_leftover(path: Path, state: str) -> bool:
    """Whether ``path``, directly in a job folder, is something a ``start`` or
    ``fill`` killed before its first save leaves: the job's lock, a temp file
    of the job file, or a temp file of the lock whose writer is gone
    (``util.writer_gone``). Exact names, each carrying the job's id; real
    files only. Both commands save the job file before anything else is
    written in the folder, so nothing else can be there."""
    name = path.name
    if path.is_symlink() or not path.is_file():
        return False
    if name == f"{state}.lock":
        return True
    found = util.temp_file_of(name)
    if found is None:
        return False
    target, pid = found
    if target == state:
        return True
    return target == f"{state}.lock" and util.writer_gone(path, pid)


def _only_killed_leftovers(folder: Path, state: str) -> bool:
    try:
        return all(_killed_leftover(p, state) for p in folder.iterdir())
    except OSError:
        return False


def purge(paths: ProjectPaths, identifier: str, *, dry_run: bool) -> list[Path]:
    """ENG-21: every file of the job or workspace (folder, locks, temp files,
    inbox, cache copies). Returns what was (or would be) removed.

    Accepts only a job id (``output/<job_id>/`` holding ``<job_id>.job.json``,
    or empty) or a workspace id (``authoring/<pack>/`` holding
    ``workspace.json``) whose folder is a real directory directly under the
    project root's ``output/`` or ``authoring/``. Anything else is refused:
    UsageError for a string that is no id, JobNotFound / WorkspaceNotFound for
    a missing folder, StateConflict for a folder that is not one of ours.
    Takes the job's (workspace's) lock; LockedError while it is in use. The
    shared cache ``<root>/.coquill/cache/`` is keyed by template, not by job,
    and is not touched.

    A job folder with no job file is also accepted when everything in it is
    what a ``start`` or ``fill`` killed before its first save leaves
    (``_killed_leftover``; owner's ruling of 2026-12-06, DESIGN.md §9.8). The
    job's own lock is taken, so a command still running there refuses the
    purge, and the folder is checked again once the lock is held. One file of
    any other name (a document, the record, a staging folder) and the folder
    is refused as before: purge cannot tell such a file from the user's."""
    kind = classify_id(identifier)
    if kind == "job":
        folder, base = job_dir(paths, identifier), paths.output
        state_file = folder / f"{identifier}.job.json"
        missing = JobNotFound(f"no job {identifier} in {paths.output}")
    elif kind == "workspace":
        folder, base = workspace_dir(paths, identifier), paths.authoring
        state_file = folder / WORKSPACE_FILE
        missing = WorkspaceNotFound(f"no workspace {identifier} in {paths.authoring}")
    else:
        raise UsageError(
            f"{identifier!r} is neither a job id nor an authoring workspace id",
            hint="purge takes e.g. nda_2026-11-29_01 or author/NDA",
        )
    if not os.path.lexists(folder):
        raise missing
    if folder.is_symlink() or not folder.is_dir():
        raise StateConflict(f"refusing to purge {folder}: not a real folder")
    real_base = base.resolve()
    if folder.resolve().parent != real_base or not _inside(
        folder.resolve(), paths.root.resolve()
    ):
        raise StateConflict(f"refusing to purge {folder}: outside {base}")
    killed = False
    if not state_file.is_file() and any(folder.iterdir()):
        if kind != "job" or not _only_killed_leftovers(folder, state_file.name):
            raise StateConflict(
                f"refusing to purge {folder}: it holds files but no "
                f"{state_file.name}, so it is not a CoQuill folder"
            )
        killed = True
    held = state_file.is_file() or killed
    lock_target = state_file if held else folder / ".purge"
    with util.FileLock(lock_target, command="purge"):
        if killed and (
            state_file.is_file() or not _only_killed_leftovers(folder, state_file.name)
        ):
            raise StateConflict(
                f"refusing to purge {folder}: it changed while purge was starting",
                hint=f"run `status`, then purge {identifier} again if it is still wanted",
            )
        listed = [p for p in _files_under(folder) if p != Path(f"{lock_target}.lock")]
        if not dry_run:
            shutil.rmtree(folder)
    return listed
