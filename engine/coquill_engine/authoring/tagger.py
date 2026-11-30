"""S4 tag insertion on a copy (AUT-5). Owner: WP-I.

Character-offset run splitting; tag run copies the literal's formatting when
uniform, else TagRefused (unless format_policy=first_char). Fails closed on
field results, bookmark/comment/other range boundaries, existing tracked
changes, content controls and text-box paragraphs unless both copies are
tagged. Whole-paragraph conditions use ``{%p %}``. Right-to-left within a
paragraph so offsets stay valid.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def apply_plan(base, plan, out):
    """-> list of per-entry results; raises TagRefused naming location and reason."""
    raise not_implemented("authoring.tagger.apply_plan")
