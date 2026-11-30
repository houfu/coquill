"""Text-mode formatter. Owner: WP-D0.

Grammar: DESIGN.md §10.2. Budget and degradation order: §10.5. The first
line is always ``state: <state>  mode: <mode>  job: <id>`` (or
``workspace: <id>`` / nothing for jobless commands).
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented
from coquill_engine.schema.response import Response


def format_text(resp: Response) -> str:
    """Render, then shrink to the budget for the command (``protocol.budget``)
    by the fixed degradation order. Never drops the state line, rejected lines
    (first 10, then a count), confirm lines, gate changes, progress, errors or
    the footer."""
    raise not_implemented("format_text")


def format_error_minimal(
    code: str, message: str, hint: str | None, mode: str = "admin"
) -> str:
    """Used by cli.main when formatting itself fails or is not built yet."""
    lines = [f"state: error  mode: {mode}", f"error: {code}: {message}"]
    if hint:
        lines.append(f"hint: {hint}")
    return "\n".join(lines) + "\n"
