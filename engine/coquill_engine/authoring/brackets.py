"""Bracket-shape classification (report 14 item 1). Owner: WP-G. Stdlib only.

Shapes: blank (``[•]``, ``[*]``, ``[insert ...]``, ``____``), default
(``[Singapore]``), alternatives (``[one/three]``, adjacent brackets, ``member[s]``),
optional (whole-clause brackets, "delete as appropriate"), drafting_note
(``[Drafting Note: ...]``), excluded (neutral citations ``[2020] SGCA 1``,
``[sic]``, editorial), unknown. Also words-and-figures pairs and execution blocks.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def classify(text: str) -> list:
    """-> list[schema.authoring.Signal] with ``shape`` set."""
    raise not_implemented("authoring.brackets.classify")


def words_figures(text: str) -> list:
    """``thirty (30) days``, ``SGD 48,000 (... forty-eight thousand)`` -> Signals."""
    raise not_implemented("authoring.brackets.words_figures")


def execution_blocks(paragraphs: list) -> list:
    """Anchors: IN WITNESS WHEREOF, executed as a deed, SIGNED by, By:/Name:/Title:."""
    raise not_implemented("authoring.brackets.execution_blocks")
