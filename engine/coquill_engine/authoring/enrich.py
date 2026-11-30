"""S5 enrich: compile + lint + the readable question table (decision 17). Owner: WP-J.

The model's overlay draft arrives as a YAML body; code validates it
(``template.overlay.load_overlay``), compiles the tagged template with it,
and returns one row per question: label, help, type, default, rule.
Errors block S6.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def enrich(ws, overlay_yaml: str | None, *, now: str):
    """-> StageReport with ``table``."""
    raise not_implemented("authoring.enrich.enrich")
