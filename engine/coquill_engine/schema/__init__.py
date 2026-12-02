"""Frozen shapes shared by every module (DESIGN.md §3). Owned by no builder:
a change here goes through the coordinator, because a dozen modules depend on
it. Standard library only."""

from __future__ import annotations

from coquill_engine.schema._base import dumps, from_jsonable, loads, to_jsonable

__all__ = ["dumps", "from_jsonable", "loads", "to_jsonable"]
