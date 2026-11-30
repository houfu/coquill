"""S6 prove: round trip and unseen combinations (AUT-7). Owner: WP-J.

Renders each source's answer file (model-drafted YAML body) and compares with
the source on text, per-character formatting, pPr/numbering, tables,
sections and other parts; labels deviations KNOWN (plan rows), NOISE
(declared normalisations: edge whitespace) or UNEXPECTED. Renders branch
combinations no source shows (all gate assignments up to 16, then pairwise)
to text for reading. Zero UNEXPECTED is required before S7.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def prove(ws, answers: dict, *, now: str):
    """-> RoundTripReport (prove/roundtrip.json) + StageReport."""
    raise not_implemented("authoring.prove.prove")
