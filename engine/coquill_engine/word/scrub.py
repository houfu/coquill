"""Metadata scrub (ENG-18; report 13 item 4). Owner: WP-C2. Uses ``ox``.

Runs on every rendered output (render path) and at freeze (authoring), after
the invariant check. Removes :data:`DEFAULT_SCRUB` (plus overlay
``scrub.remove``, minus ``scrub.keep``); reports :data:`REPORT_ONLY` items.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from coquill_engine.errors import not_implemented

DEFAULT_SCRUB = (
    "core:creator",
    "core:lastModifiedBy",
    "core:revision",
    "core:lastPrinted",
    "core:title",
    "core:subject",
    "core:keywords",
    "core:description",
    "core:category",
    "app:Company",
    "app:Manager",
    "app:Template",
    "app:TotalTime",
    "app:HyperlinkBase",
    "settings:attachedTemplate",
    "settings:rsids",
    "settings:mailMerge",
    "part:people.xml",
    "part:comments",
    "part:webSettings.xml",
    "part:glossary",
    "rels:external-non-hyperlink",
    "part:customXml-unbound",
)
REPORT_ONLY = (
    "custom:*",
    "hyperlink-targets",
    "alt-text",
    "hidden-text",
    "embedded-objects",
    "embedded-fonts",
    "settings:documentProtection",
)


@dataclass
class ScrubResult:
    removed: list[str] = field(default_factory=list)
    reported: dict[str, str] = field(default_factory=dict)  # item -> value
    refused: list[str] = field(default_factory=list)  # external template targets


def scrub(
    docx: Path, out: Path, *, keep: list[str] = (), remove: list[str] = ()
) -> ScrubResult:
    """Write a scrubbed copy. ``keep`` wins over DEFAULT_SCRUB; custom
    properties read by a DOCPROPERTY field are always kept."""
    raise not_implemented("scrub")
