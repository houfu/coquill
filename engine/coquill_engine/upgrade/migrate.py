"""``migrate``: v2 ``config.yaml`` -> ``coquill.yaml`` (ENG-11). Owner: WP-K.

Preserves v3 output by default: v2 ``date``/``number``/``email`` fields become
``text`` (v3 printed what the user typed) with a note suggesting the typed
form; ``--typed`` keeps the types. ``question`` -> ``ask``, ``format_hint`` ->
``help``, ``choices`` -> choices, groups -> groups (``condition`` dropped:
structure), loop groups -> list ``fields``, ``len(x) >= n`` validation ->
``min_items``, other validation -> rules when expressible, else a note.
Never deletes config.yaml; refuses to overwrite an existing coquill.yaml.
"""

from __future__ import annotations

from pathlib import Path

from coquill_engine.errors import not_implemented


def migrate(pack_dir: Path, *, write: bool, typed: bool = False):
    """-> (overlay_yaml_text, notes: list[str])."""
    raise not_implemented("migrate")
