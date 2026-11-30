"""S0 intake (AUT-1, AUT-3, AUT-9, AUT-16). Owner: WP-G.

Copies each source into ``sources/<source_id>.docx`` (hash checked after copy),
runs ``word.census.census``, records provenance and the reuse confirmation.
Refuse-disposition constructs block the source with SRC findings.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def intake(ws, sources: list, *, base: str, provenance: dict, now: str):
    """-> schema.authoring.StageReport."""
    raise not_implemented("authoring.intake.intake")
