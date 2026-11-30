"""First-run notice and its acknowledgement (GEN-9, GEN-16). Owner: WP-D.

The acknowledgement lives in ``<root>/.coquill/notice.json`` when the folder
is connected, and is always copied into each job file (``JobFile.notice``) so a
scratch-folder job carries its own.

Stdlib only. The notice is short on purpose: it travels in the ``start``
response, which is held to the interview budget (DESIGN.md §10.5).
"""

from __future__ import annotations

import json

from coquill_engine.paths import ProjectPaths
from coquill_engine.schema.job import NoticeAck

NOTICE_VERSION = "1"
ROLES = ("lawyer", "supervised", "self")
NOTICE_FILE = "notice.json"

_BASE = (
    "Your answers pass through Claude to fill the template. The job file and "
    "the documents made from it hold client information: keep them as you keep "
    "client files."
)

#: Scope wording by role (GEN-16).
_SCOPE = {
    "lawyer": (
        "CoQuill fills your template with the answers given; it gives no legal "
        "advice and you remain responsible for the document."
    ),
    "supervised": (
        "CoQuill fills the template with the answers given and gives no legal "
        "advice; have the document checked by your supervising lawyer before use."
    ),
    "self": (
        "CoQuill fills in a template; it is not a lawyer and gives no legal advice. "
        "If the document matters, have a lawyer check it before you sign."
    ),
}

_ASK = (
    "Tell the user this, ask their role, then record it: "
    "notice --role lawyer|supervised|self."
)


def notice_text(role: str | None) -> str:
    """Scope wording varies by role (GEN-16). ``None``: the notice shown before
    any acknowledgement, which ends by asking for the role."""
    if role is None:
        return f"{_BASE} {_ASK}"
    if role not in _SCOPE:
        raise ValueError(f"unknown role {role!r}; one of {', '.join(ROLES)}")
    return f"{_BASE} {_SCOPE[role]}"


def _file(paths: ProjectPaths):
    return paths.state / NOTICE_FILE


def current_ack(paths: ProjectPaths) -> NoticeAck | None:
    """The project's acknowledgement, or None when there is none (or the file
    cannot be read: the notice is then simply shown again)."""
    if paths is None:
        return None
    try:
        raw = json.loads(_file(paths).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    role, at, version = raw.get("role"), raw.get("at"), raw.get("notice_version")
    if role not in ROLES or not isinstance(at, str) or not isinstance(version, str):
        return None
    return NoticeAck(role=role, at=at, notice_version=version)


def record_ack(paths: ProjectPaths, role: str, *, at: str) -> NoticeAck:
    """Write ``<root>/.coquill/notice.json`` (date and role) atomically."""
    from coquill_engine import util
    from coquill_engine.schema._base import to_jsonable

    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}; one of {', '.join(ROLES)}")
    ack = NoticeAck(role=role, at=at, notice_version=NOTICE_VERSION)
    data = json.dumps(to_jsonable(ack), ensure_ascii=False, indent=2) + "\n"
    util.atomic_write(_file(paths), data.encode("utf-8"))
    return ack
