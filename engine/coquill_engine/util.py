"""Small shared I/O helpers. Owner: WP-E (job store). Stdlib only.

``atomic_write`` is the only way the engine writes a state file (job file,
workspace.json, cache, overlay drafts).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import socket
import time
from pathlib import Path
from typing import Any

from coquill_engine.errors import LockedError

#: A lock older than this whose owner is gone is broken (DESIGN.md §9.8).
STALE_LOCK_SECONDS = 600
#: Infix of atomic_write's temp files: ``<name>.tmp-<pid>-<rand>``.
TMP_INFIX = ".tmp-"
#: Infix of a stale lock being broken: ``<name>.lock.stale-<pid>-<rand>``.
STALE_INFIX = ".stale-"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _fsync_dir(directory: Path) -> None:
    """Best effort: not every platform can open or fsync a directory."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes) -> None:
    """Write ``path.tmp-<pid>-<rand>`` in the same directory, flush + fsync,
    ``os.replace`` onto ``path``, then fsync the directory (best effort on
    platforms without directory fsync). A crash leaves the old file or the new
    one, never a partial file. A kill between the write and the rename leaves
    the temp file: readers ignore it, the next command that takes the job's
    lock removes it (``job.store.clear_leftovers``, DESIGN.md §9.8), and
    ``purge`` removes whatever is left."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}{TMP_INFIX}{os.getpid()}-{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o644)
    try:
        try:
            _write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(path.parent)


_O_BINARY = getattr(os, "O_BINARY", 0)

_TEMP_RE = re.compile(r"(.+)" + re.escape(TMP_INFIX) + r"(\d+)-[0-9a-f]{8}")


def temp_file_of(name: str) -> tuple[str, int] | None:
    """``(target name, pid)`` when ``name`` has exactly the shape of a temp file
    made by ``atomic_write`` or ``FileLock`` (``<target>.tmp-<pid>-<8 hex>``);
    None for any other name."""
    m = _TEMP_RE.fullmatch(name)
    return (m.group(1), int(m.group(2))) if m else None


def writer_gone(path: Path, pid: int) -> bool:
    """Whether the process that made the temp file ``path`` can no longer be
    using it, by the rule that breaks a lock (DESIGN.md §9.8): its pid is not
    alive on this host, or the file is older than 10 minutes."""
    if _pid_alive(pid) is False:
        return True
    try:
        return time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS
    except OSError:
        return False


def _parse_iso(text: str) -> dt.datetime:
    value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def utc_now() -> dt.datetime:
    """Now in UTC, honouring ``COQUILL_NOW`` (same parsing as ``cli._now``)."""
    fixed = os.environ.get("COQUILL_NOW")
    if fixed:
        return _parse_iso(fixed)
    return dt.datetime.now(dt.timezone.utc)


def utc_now_iso() -> str:
    """ISO 8601 UTC with ``Z``, second precision. Honours ``COQUILL_NOW``
    (ISO timestamp) for deterministic tests."""
    return utc_now().replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pid_alive(pid: int) -> bool | None:
    """True / False on POSIX; None when it cannot be checked (Windows, where
    ``os.kill(pid, 0)`` is not a harmless probe)."""
    if os.name == "nt" or pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    except OSError:
        return None
    return True


class FileLock:
    """Exclusive advisory lock ``<path>.lock`` created with O_CREAT|O_EXCL,
    holding ``{"pid", "host", "at", "command"}``. A lock older than 10 minutes
    whose pid is not alive on this host is broken with an event. Raises
    LockedError ("job open elsewhere"). Context manager.

    Amended rule (DESIGN.md §9.8, 2026-12-01): broken at once when taken on
    this host by a pid no longer alive; broken when older than 10 minutes
    whatever the host or pid. A lock whose contents cannot be read (killed
    between create and write) is aged by its file time against the real
    clock. After a
    successful ``__enter__``, ``broken`` holds the stale lock's contents when
    one was broken (``job.store.open_job`` records it as a ``resumed`` event),
    else None. ``__exit__`` removes the lock only if it is still ours and
    tolerates it being gone (``purge`` deletes it)."""

    def __init__(self, path: Path, *, command: str) -> None:
        self.path = path
        self.command = command
        self.lock_path = Path(f"{path}.lock")
        self.broken: dict[str, Any] | None = None
        self._content: bytes | None = None

    # -- acquiring -------------------------------------------------------------

    def _payload(self) -> bytes:
        record = {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "at": utc_now_iso(),
            "command": self.command,
        }
        return (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")

    def _try_create(self) -> bool:
        """Publish a complete lock record atomically: write it to a private
        temp file, then hard-link that file to ``<path>.lock`` (``link`` fails
        if the lock exists, like O_EXCL). A process killed at any point leaves
        either no lock or a whole record whose pid the next command can check;
        never an empty or half-written one, which could only be aged out after
        10 minutes. Where hard links are not supported, falls back to O_EXCL
        followed by a write."""
        content = self._payload()
        tmp = Path(f"{self.lock_path}{TMP_INFIX}{os.getpid()}-{secrets.token_hex(4)}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o644)
        try:
            try:
                _write_all(fd, content)
            finally:
                os.close(fd)
            try:
                os.link(tmp, self.lock_path)
            except FileExistsError:
                return False
            except OSError:
                return self._try_create_exclusive(content)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        self._content = content
        return True

    def _try_create_exclusive(self, content: bytes) -> bool:
        try:
            fd = os.open(
                self.lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o644
            )
        except FileExistsError:
            return False
        try:
            _write_all(fd, content)
        finally:
            os.close(fd)
        self._content = content
        return True

    def _read_holder(self) -> tuple[bytes, dict[str, Any] | None] | None:
        try:
            raw = self.lock_path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            holder = json.loads(raw.decode("utf-8"))
            if not isinstance(holder, dict):
                holder = None
        except (UnicodeDecodeError, ValueError):
            holder = None
        return raw, holder

    def _age_seconds(self, holder: dict[str, Any] | None) -> float:
        if holder is not None and isinstance(holder.get("at"), str):
            try:
                return (utc_now() - _parse_iso(holder["at"])).total_seconds()
            except ValueError:
                pass
        try:
            return time.time() - self.lock_path.stat().st_mtime
        except OSError:
            return 0.0

    def is_stale(self, holder: dict[str, Any] | None) -> bool:
        """DESIGN.md §9.8: broken (a) at once when taken on this host by a pid
        that is no longer alive, or (b) when older than 10 minutes, whatever
        the host or pid."""
        if holder is not None and holder.get("host") == socket.gethostname():
            pid = holder.get("pid")
            if isinstance(pid, int) and _pid_alive(pid) is False:
                return True
        return self._age_seconds(holder) > STALE_LOCK_SECONDS

    def _break(self, raw: bytes) -> bool:
        """Move the stale lock aside; if what we moved is not the lock we judged
        (someone replaced it meanwhile), put it back. True if broken."""
        aside = Path(
            f"{self.lock_path}{STALE_INFIX}{os.getpid()}-{secrets.token_hex(4)}"
        )
        try:
            os.rename(self.lock_path, aside)
        except FileNotFoundError:
            return False
        try:
            moved = aside.read_bytes()
        except OSError:
            moved = raw
        if moved != raw:
            try:
                os.link(aside, self.lock_path)  # fails if a new lock exists
            except OSError:
                pass
            aside.unlink(missing_ok=True)
            return False
        aside.unlink(missing_ok=True)
        return True

    def __enter__(self) -> "FileLock":
        for _ in range(5):
            if self._try_create():
                return self
            found = self._read_holder()
            if found is None:
                continue  # released between our attempts
            raw, holder = found
            if not self.is_stale(holder):
                holder = holder or {}
                raise LockedError(
                    "job open elsewhere",
                    hint=(
                        "another CoQuill command is using this job; wait for it to "
                        "finish and try again"
                    ),
                    details={
                        "lock": str(self.lock_path),
                        "command": holder.get("command"),
                        "since": holder.get("at"),
                    },
                )
            if self._break(raw):
                self.broken = holder if holder is not None else {"unreadable": True}
        raise LockedError("job open elsewhere", details={"lock": str(self.lock_path)})

    def __exit__(self, *exc: object) -> None:
        if self._content is None:
            return None
        try:
            if self.lock_path.read_bytes() == self._content:
                self.lock_path.unlink()
        except FileNotFoundError:
            pass
        self._content = None
        return None
