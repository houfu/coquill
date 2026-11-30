"""Job file persistence (ENG-5, ENG-19, GEN-14). Owner: WP-E. Stdlib only.

* ``create`` picks the id ``<pack>_<YYYY-MM-DD>_<NN>`` (NN = next free, 2+
  digits, scanning ``output/``), a random ``job_uid`` and the terminator.
* ``open_job`` locks (``util.FileLock``) and loads; ``save`` checks the event
  log of the in-memory job starts with the on-disk log (append-only), bumps
  ``updated_at`` and writes atomically.
* ``import_job_file`` (``resume <file>``) copies an attached job file into
  ``output/<job_id>/`` (refusing to overwrite a job with a longer log).
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented
from coquill_engine.paths import ProjectPaths
from coquill_engine.schema.job import JobFile


def create(paths: ProjectPaths, *, pack: str, today: str) -> JobFile:
    raise not_implemented("store.create")


def load(paths: ProjectPaths, job_id: str) -> JobFile:
    """Read without locking (status, explain). JobNotFound / ModeError."""
    raise not_implemented("store.load")


def open_job(paths: ProjectPaths, job_id: str, *, command: str):
    """Context manager yielding a locked JobFile; the caller calls ``save``."""
    raise not_implemented("store.open_job")


def save(paths: ProjectPaths, job: JobFile) -> Path:
    raise not_implemented("store.save")


def list_jobs(paths: ProjectPaths) -> list[JobFile]:
    raise not_implemented("store.list_jobs")


def find_replayable_start(paths: ProjectPaths, fingerprint: str) -> JobFile | None:
    """A job whose ``start_fingerprint`` matches, whose only turn is the start
    turn, and which is collecting: a retried ``start`` returns it (DESIGN.md §9.5)."""
    raise not_implemented("store.find_replayable_start")


def import_job_file(paths: ProjectPaths, file: Path) -> JobFile:
    raise not_implemented("store.import_job_file")


def purge(paths: ProjectPaths, identifier: str, *, dry_run: bool) -> list[Path]:
    """ENG-21: every file of the job or workspace (folder, locks, temp files,
    inbox, cache copies). Returns what was (or would be) removed."""
    raise not_implemented("store.purge")
