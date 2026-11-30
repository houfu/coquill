"""S7 freeze, Gate 2 (AUT-8, AUT-9, AUT-16, ENG-18). Owner: WP-J.

Refuses without provenance and reuse confirmation for every source, with any
UNEXPECTED deviation, or with a leak (any source value of >= 4 chars that is
not in the template's base text, found in any pack file incl. docProps and
tests). Scrubs metadata, writes fictitious regression tests
(``tests/<name>.answers.yaml`` + ``.expected.txt``), sets status ready,
approved {by,on,template_sha256}, writes ``templates/<pack>/versions/<version>/``
(write-once) and the pack root copy. Shows model-suggested wording rows again.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def freeze(ws, *, by: str, version: str, now: str):
    """-> FreezeRecord; raises FreezeBlocked."""
    raise not_implemented("authoring.freeze.freeze")
