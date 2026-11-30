"""First-run notice and its acknowledgement (GEN-9, GEN-16). Owner: WP-D.

The acknowledgement lives in ``<root>/.coquill/notice.json`` when the folder
is connected, and is always copied into each job file (``JobFile.notice``) so a
scratch-folder job carries its own.
"""

from __future__ import annotations

from coquill_engine.paths import ProjectPaths
from coquill_engine.schema.job import NoticeAck
from coquill_engine.errors import not_implemented

NOTICE_VERSION = "1"
ROLES = ("lawyer", "supervised", "self")


def notice_text(role: str | None) -> str:
    """Scope wording varies by role (GEN-16)."""
    raise not_implemented("notice_text")


def current_ack(paths: ProjectPaths) -> NoticeAck | None:
    raise not_implemented("current_ack")


def record_ack(paths: ProjectPaths, role: str, *, at: str) -> NoticeAck:
    raise not_implemented("record_ack")
