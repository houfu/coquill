"""Small shared I/O helpers. Owner: WP-E (job store). Stdlib only.

``atomic_write`` is the only way the engine writes a state file (job file,
workspace.json, cache, overlay drafts).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from coquill_engine.errors import not_implemented


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    """Write ``path.tmp-<pid>-<rand>`` in the same directory, flush + fsync,
    ``os.replace`` onto ``path``, then fsync the directory (best effort on
    platforms without directory fsync). A crash leaves the old file or the new
    one, never a partial file. Stray ``*.tmp-*`` files are ignored by readers
    and removed by ``purge``."""
    raise not_implemented("atomic_write")


class FileLock:
    """Exclusive advisory lock ``<path>.lock`` created with O_CREAT|O_EXCL,
    holding ``{"pid", "host", "at", "command"}``. A lock older than 10 minutes
    whose pid is not alive on this host is broken with an event. Raises
    LockedError ("job open elsewhere"). Context manager."""

    def __init__(self, path: Path, *, command: str) -> None:
        self.path = path
        self.command = command

    def __enter__(self) -> "FileLock":
        raise not_implemented("FileLock")

    def __exit__(self, *exc: object) -> None:
        return None


def utc_now_iso() -> str:
    """ISO 8601 UTC with ``Z``, second precision. Honours ``COQUILL_NOW``
    (ISO timestamp) for deterministic tests."""
    raise not_implemented("utc_now_iso")
