"""Workspace lifecycle, stage bookkeeping and provenance (AUT-1, AUT-16). Owner: WP-G.

Re-running a stage marks every later stage ``stale``; ``author status``
reports stages and the next action. Turns use the same idempotency rule as jobs.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def create(paths, pack: str, *, entry: str = "S0", now: str):
    """New ``authoring/<pack>/``; WorkspaceExists -> StateConflict."""
    raise not_implemented("authoring.workspace.create")


def load(paths, workspace_id: str):
    """-> schema.authoring.Workspace (ModeError for a job id)."""
    raise not_implemented("authoring.workspace.load")


def open_workspace(paths, workspace_id: str, *, command: str):
    """Locked context manager, as job.store.open_job."""
    raise not_implemented("authoring.workspace.open_workspace")


def save(paths, ws) -> None:
    """Atomic; append-only events."""
    raise not_implemented("authoring.workspace.save")


def mark_stage(
    ws, stage: str, status: str, *, now: str, inputs_sha256: str | None = None
) -> None:
    """Sets the stage; later stages become stale."""
    raise not_implemented("authoring.workspace.mark_stage")
