"""T1 by the per-pull-request byte proxy (bytes / 3 = estimated tokens):
SKILL.md <= 6,000 bytes (2,000 tokens), references/authoring.md <= 12,000
bytes (4,000 tokens), and a generation session never reads the authoring
reference. The real count with the pinned model's tokenizer is a release step.
"""

from __future__ import annotations

import re

import pytest
from test_skill_files import (
    AUTHORING,
    AUTHORING_MAX_BYTES,
    SKILL,
    SKILL_MAX_BYTES,
    text,
)


@pytest.mark.req("T1")
def test_skill_and_authoring_reference_within_budget():
    assert len(SKILL.read_bytes()) <= SKILL_MAX_BYTES
    assert len(AUTHORING.read_bytes()) <= AUTHORING_MAX_BYTES


@pytest.mark.req("T1")
def test_authoring_reference_read_only_for_authoring():
    src = text(SKILL)
    assert re.search(
        r"For an authoring request .{0,80}read `references/authoring\.md` first; never read it otherwise",
        src,
    )
