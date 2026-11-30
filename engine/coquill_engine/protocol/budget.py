"""Token budgeting (T2). Owner: WP-D0. Stdlib only.

The estimator is deliberately pessimistic and deterministic: one token per
three UTF-8 bytes, rounded up. Release CI also counts with the pinned model's
tokenizer (T1/T2 real numbers); this proxy gates every pull request.
"""

from __future__ import annotations

import math

#: Interview responses (start/set/status/explain/skip/undo/...): hard cap.
INTERVIEW_BUDGET = 1100
#: One page of the confirmation table.
TABLE_PAGE_BUDGET = 1100
#: status <job> resume card.
RESUME_CARD_BUDGET = 400
#: Echoed values longer than this are shortened to 60 chars + "... (N chars)".
ECHO_MAX_CHARS = 80
#: help text per ask.
HELP_MAX_CHARS = 160
MAX_ASKS = 3
#: Line caps before "+M more (status <job>)". Under budget pressure the
#: rejected cap drops to MAX_REJECTED_PRESSED.
MAX_REJECTED_LISTED = 10
MAX_REJECTED_PRESSED = 3
MAX_CONFIRM_LISTED = 8
MAX_GATE_LINES = 6
MAX_FINDING_LINES = 5
#: Rows of one review-table page must fit this many estimated tokens.
TABLE_ROWS_BUDGET = 800


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8")) / 3)


def row_tokens(label: str, value: str, source: str) -> int:
    """Estimated tokens of one rendered review row ``| label | value | source |``
    (value already truncated by the caller). The ONE function job.state (WP-F)
    and protocol.text (WP-D0) both use for paging."""
    return estimate_tokens(f"| {label} | {value} | {source} |\n")
