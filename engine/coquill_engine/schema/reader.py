"""What a template reader hands the compiler. FROZEN (DESIGN.md §4.2).

Two readers may produce this: ``word.adapter.read_template`` (docxtpl's
pre-processing, needs lxml) and, only if product check 1 fails, the ENG-16
standard-library reader. The compiler depends on this shape only, so swapping
readers changes nothing above it. ENG-16's equivalence test compares the
:class:`PartSource` ``text`` ASTs and the :class:`ParagraphFacts` of both.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coquill_engine.schema.common import Story


@dataclass
class ParagraphFacts:
    """DOM facts about one ``w:p`` that compile-time structure lint needs
    (ENG-17 lint side; DESIGN.md §6.3). Gathered *before* docxtpl's tag join, so
    anchors that the join would delete are still visible (DOC006).

    ``cell``: ``"tbl<i>/tr<j>/tc<k>"`` when inside a table cell, else None.
    ``cell_paragraphs``: number of ``w:p`` directly in that cell.
    ``row_count``: rows in the enclosing table (for DOC008).
    ``fields``: ``[{"type": "REF", "target": "_Ref123", "span": [s, e]}]``.
    ``anchors``: ``[{"kind": "bookmark"|"comment"|"footnote_ref"|"endnote_ref",
    "id": "7", "name": "_Ref1", "pos": n, "end": m, "role": ...}]`` with
    ``pos``/``end`` character offsets in ``raw_text`` and ``role`` saying which
    marker it is (start, end, reference; see ``word.parts.paragraph_facts``).
    ``raw_text`` is the paragraph text before tag joining (look-alike lint).
    """

    index: int
    path: str
    raw_text: str
    style: str | None = None
    cell: str | None = None
    cell_paragraphs: int = 0
    row_count: int = 0
    has_sectpr: bool = False
    numbered: bool = False
    in_textbox: bool = False
    in_field_result: list[list[int]] = field(default_factory=list)
    in_content_control: bool = False
    data_bound: bool = False
    hidden_spans: list[list[int]] = field(default_factory=list)
    fields: list[dict[str, object]] = field(default_factory=list)
    anchors: list[dict[str, object]] = field(default_factory=list)


#: Core properties docxtpl 0.20.2 renders (verified against vendored docxtpl).
RENDERED_PROPERTIES = (
    "core:author",
    "core:comments",
    "core:identifier",
    "core:language",
    "core:subject",
    "core:title",
)


@dataclass
class PartSource:
    """One package part.

    ``text`` is the *compile-time text*, built so that Jinja's ``lineno`` of
    any node equals ``paragraph index + 1`` (DESIGN.md §4.2):

    1. In the raw part XML, insert the marker ``<!--cqp:N-->`` immediately
       before every ``w:p``/``w:tr``/``w:tc`` start tag, self-closed ones
       included (``<w:p``, ``<w:tr`` or ``<w:tc`` followed by whitespace, ``>`` or
       ``/``, which excludes
       ``w:pPr``/``w:proofErr``); N = that paragraph's index, or for a row or
       cell the index of the first paragraph inside it. The XML marked is
       docxtpl's re-serialised XML for body, headers and footers, and the raw
       part XML for footnotes, endnotes and comments. Known limit: a tag after
       a text box in the same paragraph gets the box's line.
    2. Run docxtpl's ``patch_xml``. ``{%p %}``/``{%tr %}``/``{%tc %}`` replace
       their whole paragraph/row/cell by the bare tag, so the markers inside a
       removed row vanish; the marker in front of it survives.
    3. Remove every newline, then replace each surviving marker by as many
       newline characters as needed to move to line N+1 (none when already there).
       Verified need: on probes d2/d3 the patched XML has 3 ``<w:p`` starts
       where the raw XML has 7 and 5.

    The ``p``/``tr``/``tc``/``r`` prefix is gone after patching, so
    ``TreeNode.block`` comes from ``ParagraphFacts.raw_text`` of the node's
    paragraph: the k-th block tag on that line matches the k-th
    block-tag opening (``{%p``, ``{%tr``, ``{%tc``, ``{%r`` or plain ``{%``) in the raw text. This text is used
    for analysis only; rendering always goes back to the package.
    ``rendered`` says whether the renderer fills this part (ENG-15): False for
    endnotes and comments, whose tags are lint errors.

    ``docProps/core.xml`` is special: its PartSource holds one "paragraph"
    per property, in the order of :data:`RENDERED_PROPERTIES` then any other
    property; only the six docxtpl 0.20.2 ``render_properties`` fills are
    rendered (``ParagraphFacts.path`` = ``core:title`` etc.). A tag in any other
    property (keywords, category, ...) is DOC020. ``core:comments`` is
    ``dc:description``, so the description *is* rendered.
    """

    part: str
    story: Story
    text: str
    rendered: bool = True
    paragraphs: list[ParagraphFacts] = field(default_factory=list)


@dataclass
class TemplateSource:
    """``tracked_changes``: element names found anywhere (``ins``, ``del``,
    ``moveFrom``, ``rPrChange``...); non-empty means the renderer refuses.
    ``comments``: True when a comments part exists or any comment anchor
    (range or reference) appears without one. ``external_template``:
    ``settings.xml`` ``attachedTemplate`` target when it is not local."""

    path: str
    sha256: str
    parts: list[PartSource] = field(default_factory=list)
    tracked_changes: list[str] = field(default_factory=list)
    comments: bool = False
    external_template: str | None = None
    reader: str = "docxtpl"  # docxtpl | stdlib (ENG-16)
