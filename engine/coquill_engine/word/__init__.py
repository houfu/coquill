"""The Word boundary (DESIGN.md §2.2).

Nothing outside this subpackage imports ``lxml``, ``docx`` or ``docxtpl``.
Inside it, ``adapter.py`` is the only importer of docxtpl and python-docx
(ENG-20) and ``ox.py`` the only importer of lxml. All such imports happen
inside functions, so every module imports with the standard library alone.
Read-only checks over output packages (``structure``, ``text``) use
``zipfile`` + ``xml.etree.ElementTree`` and need no native library.
"""

from __future__ import annotations

from typing import Callable

from coquill_engine.schema.reader import TemplateSource


def reader_for() -> Callable[..., TemplateSource]:
    """The template reader to use: ``adapter.read_template`` when docxtpl and
    lxml import, else the ENG-16 stdlib reader if built, else a function that
    raises DependencyMissing (``needed_for="reading a Word template"``)."""
    from coquill_engine.word import adapter

    if adapter.available().can_read:
        return adapter.read_template
    from coquill_engine.errors import DependencyMissing

    def _missing(*_a, **_k) -> TemplateSource:
        raise DependencyMissing(
            "lxml is not available, so Word templates cannot be read",
            details={
                "missing": adapter.available().missing,
                "needed_for": "reading a Word template",
            },
        )

    return _missing
