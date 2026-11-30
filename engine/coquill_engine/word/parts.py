"""Part names and story classification. Stdlib only. Owner: WP-C1."""

from __future__ import annotations

import re

from coquill_engine.schema.common import Story

RENDERED_PARTS = re.compile(
    r"^word/(document|header\d*|footer\d*|footnotes)\.xml$|^docProps/core\.xml$"
)


def story_of(part: str) -> Story:
    """``word/document.xml`` -> BODY, ``word/header2.xml`` -> HEADER, ..."""
    if part == "word/document.xml":
        return Story.BODY
    if re.match(r"^word/header\d*\.xml$", part):
        return Story.HEADER
    if re.match(r"^word/footer\d*\.xml$", part):
        return Story.FOOTER
    if part == "word/footnotes.xml":
        return Story.FOOTNOTES
    if part == "word/endnotes.xml":
        return Story.ENDNOTES
    if part == "word/comments.xml":
        return Story.COMMENTS
    if part.startswith("docProps/"):
        return Story.DOCPROPS
    return Story.OTHER
