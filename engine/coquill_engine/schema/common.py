"""Enums and small shapes shared by every schema. FROZEN (DESIGN.md §3)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    """Lint/rule severity. ``escalate`` needs a recorded ``!ack`` before rendering."""

    ERROR = "error"
    WARNING = "warning"
    NOTE = "note"
    ESCALATE = "escalate"


class Mode(str, Enum):
    """Every response names its mode (§5.1). ``admin`` = jobless commands."""

    INTERVIEW = "interview"
    AUTHOR = "author"
    ADMIN = "admin"


class FieldType(str, Enum):
    """The closed type set of 4.0 (DESIGN.md §8)."""

    TEXT = "text"  # one line
    TEXT_BLOCK = "text_block"  # several lines; line breaks kept as \n
    NUMBER = "number"
    MONEY = "money"
    DATE = "date"
    BOOLEAN = "boolean"
    CHOICE = "choice"
    EMAIL = "email"
    LIST = "list"  # a loop; its items have item_fields


class TemplateStatus(str, Enum):
    DRAFT = "draft"
    NEEDS_REVIEW = "needs_review"
    READY = "ready"


class Story(str, Enum):
    """Which part of the Word package a location sits in (ENG-15)."""

    BODY = "body"  # word/document.xml
    HEADER = "header"  # word/header*.xml
    FOOTER = "footer"  # word/footer*.xml
    FOOTNOTES = "footnotes"  # word/footnotes.xml
    ENDNOTES = "endnotes"  # read for lint only; never rendered
    COMMENTS = "comments"  # read for lint only; never rendered
    DOCPROPS = "docprops"  # docProps/core.xml (rendered by docxtpl)
    OVERLAY = "overlay"  # coquill.yaml (line = YAML line)
    OTHER = "other"


@dataclass
class SourceLocation:
    """Where something is. Every lint finding and field occurrence carries one.

    ``paragraph`` is the 0-based index of the ``w:p`` in its part, in document
    order, counting nested-table and text-box paragraphs (mc:Choice and
    mc:Fallback copies both count). It equals ``jinja_lineno - 1`` in the
    compile-time text the reader produces (DESIGN.md §4.2).
    ``path`` is spike 2's structural path, e.g. ``document/tbl1/tr2/tc1/p0``.
    ``line`` is used only for ``Story.OVERLAY``.
    ``span`` is ``[start, end)`` in the paragraph's plain text, when known.
    ``source_id`` is set for authoring-time locations (``src1``...).
    """

    part: str
    story: Story
    paragraph: int | None = None
    path: str | None = None
    span: list[int] | None = None
    excerpt: str | None = None
    line: int | None = None
    source_id: str | None = None

    def short(self) -> str:
        """``body ¶12`` / ``footer1 ¶0`` / ``coquill.yaml:14`` (for text responses)."""
        if self.story is Story.OVERLAY:
            return f"{self.part}:{self.line}"
        stem = self.part.rsplit("/", 1)[-1].removesuffix(".xml")
        name = "body" if stem == "document" else stem
        return f"{name} ¶{self.paragraph}" if self.paragraph is not None else name
