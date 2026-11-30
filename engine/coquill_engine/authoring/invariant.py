"""S4 invariant check, plan-aware (AUT-6). Owner: WP-I.

Check names (InvariantCheck.name): parts_identical, rels_content_types,
inventory_matches_plan, accept_safety, other_authors_unchanged, revert_text,
revert_formatting, revert_structure (pPr/numbering/tables/sections),
canonical_xml, scrub_declared. Must catch all eight planted defects of
spike 2 (tests/unit/authoring/test_planted_defects.py).
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def check(base, template, plan):
    """-> schema.authoring.InvariantReport."""
    raise not_implemented("authoring.invariant.check")
