"""lxml facade for code that must *write* Word XML faithfully (authoring
tagger/redline/accept, metadata scrub, review-copy highlighting). Owner: WP-C2.

The only module that imports lxml. Everything here imports it lazily and
raises DependencyMissing(needed_for=...) when absent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from coquill_engine.errors import not_implemented

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
}


class Package:
    """An opened .docx: ``parts`` maps part name -> bytes; ``xml(name)``
    parses lazily with lxml; ``save(path)`` writes every untouched part
    byte-for-byte and touched parts re-serialised (spike 2 discipline)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def xml(self, part: str) -> Any:
        raise not_implemented("ox.Package.xml")

    def set_xml(self, part: str, root: Any) -> None:
        raise not_implemented("ox.Package.set_xml")

    def save(self, out: Path) -> None:
        raise not_implemented("ox.Package.save")


def open_package(path: Path) -> Package:
    raise not_implemented("ox.open_package")
