"""Pack regression tests (``test <pack>``; AUT-8 tests, AUT-12). Owner: WP-K.

For each ``tests/*.answers.yaml`` run fill in a temp dir and compare the text
rendition with ``*.expected.txt`` exactly.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def run_pack_tests(pack_dir):
    """-> list of (name, passed, diff)."""
    raise not_implemented("authoring.packtest.run_pack_tests")
