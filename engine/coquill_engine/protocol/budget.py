"""Token budgeting (T2). Owner: WP-D0. Stdlib only.

The estimator is deliberately pessimistic and deterministic: one token per
three UTF-8 bytes, rounded up. Release CI also counts with the pinned model's
tokenizer (T1/T2 real numbers); this proxy gates every pull request.

Package F pages the review table with :func:`paginate_rows` (or
:func:`row_tokens`); ``protocol.text`` renders each row with
:func:`format_row`. Both go through the same function, so a page F builds is
exactly the page the formatter prints.
"""

from __future__ import annotations

import math
from typing import Sequence

from coquill_engine.schema.response import ReviewRow

#: Interview responses (start/set/status/explain/skip/undo/...): hard cap.
INTERVIEW_BUDGET = 1100
#: One page of the confirmation table (the whole review response). T2: "the
#: final confirmation table is paged and bounded separately". 80 rows of a
#: ~25-character label, a value up to ~75 characters and a short source are
#: about 40 estimated tokens each (3,200 in all), so two pages of 1,600 rows
#: plus ~300 for the rest of the response: two pages, one extra call (T4a).
TABLE_PAGE_BUDGET = 1900
#: status <job> resume card.
RESUME_CARD_BUDGET = 400
#: Echoed values longer than this are always shortened to ECHO_KEEP_CHARS
#: characters + "… (N chars)".
ECHO_MAX_CHARS = 80
ECHO_KEEP_CHARS = 60
#: Help text per ask, always.
HELP_MAX_CHARS = 160
#: Under budget pressure (shrink step 1): harder limits.
ECHO_PRESSED_CHARS = 24
HELP_PRESSED_CHARS = 60
#: Review-table cells: values longer than this are shortened to
#: TABLE_VALUE_KEEP_CHARS + "… (N chars)".
TABLE_VALUE_MAX_CHARS = 160
TABLE_VALUE_KEEP_CHARS = 140
MAX_ASKS = 3
#: Line caps before "+M more (status <job>)". Under budget pressure (shrink
#: step 7) rejected, confirm and gate lines drop to the *_PRESSED caps.
MAX_REJECTED_LISTED = 10
MAX_REJECTED_PRESSED = 3
MAX_CONFIRM_LISTED = 8
MAX_CONFIRM_PRESSED = 3
MAX_GATE_LINES = 6
MAX_GATE_PRESSED = 3
MAX_FINDING_LINES = 5
MAX_CHANGED_LISTED = 8
MAX_CHANGED_PRESSED = 3
MAX_FINDING_PRESSED = 3
MAX_GAP_LISTED = 10
MAX_GAP_PRESSED = 3
MAX_CHECK_LISTED = 10
MAX_CHECK_PRESSED = 3
MAX_OUTPUT_LISTED = 10
MAX_OUTPUT_PRESSED = 5
#: status (no job): open jobs, workspaces and damaged files, each, newest first.
MAX_STATUS_LISTED = 15
MAX_STATUS_PRESSED = 5
#: Rows of one review-table page must fit this many estimated tokens.
TABLE_ROWS_BUDGET = 1600
#: ``status <job> --fields N``: the index line of one page fits this.
FIELDS_PAGE_BUDGET = 900
#: A host question card takes 2 to 4 options (AskUserQuestion); a choice
#: with more is an ``ask:`` with its keys.
CARD_MAX_OPTIONS = 4
#: Choice keys listed on an ``ask:`` line before ``+N more``.
ASK_CHOICES_LISTED = 8


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8")) / 3)


def truncate(text: str, limit: int, keep: int | None = None) -> str:
    """``text`` unchanged when at most ``limit`` characters; else the first
    ``keep`` (default ``limit``) characters + ``"… (N chars)"``. Line breaks
    become `` / `` so one value never spans lines."""
    n = len(text)
    text = text.replace("\r\n", "\n").replace("\n", " / ")
    if len(text) <= limit:
        return text
    k = limit if keep is None else keep
    return f"{text[:k]}… ({n} chars)"


def table_cell(text: str, *, value: bool = False) -> str:
    """A Markdown table cell: pipes escaped, line breaks as `` / ``; values
    are also truncated to TABLE_VALUE_MAX_CHARS."""
    if value:
        text = truncate(text, TABLE_VALUE_MAX_CHARS, TABLE_VALUE_KEEP_CHARS)
    else:
        text = text.replace("\r\n", "\n").replace("\n", " / ")
    return text.replace("|", "\\|")


def source_cell(source: str, flag: str = "") -> str:
    """The Source column: ``source`` plus ``, <flag>`` unless already named."""
    if flag and flag not in source:
        return f"{source}, {flag}"
    return source


def format_row(label: str, value: str, source: str) -> str:
    """One rendered review row, with trailing newline, from raw strings."""
    return (
        f"| {table_cell(label)} | {table_cell(value, value=True)} "
        f"| {table_cell(source)} |\n"
    )


def row_tokens(label: str, value: str, source: str) -> int:
    """Estimated tokens of one rendered review row. Takes the *raw* label,
    value and source column text (use :func:`source_cell` to fold a flag in);
    truncation and escaping happen inside, exactly as the formatter does."""
    return estimate_tokens(format_row(label, value, source))


def review_row_tokens(row: ReviewRow) -> int:
    return row_tokens(row.label, row.value, source_cell(row.source, row.flag))


def paginate_rows(
    rows: Sequence[ReviewRow], budget: int = TABLE_ROWS_BUDGET
) -> list[list[ReviewRow]]:
    """Split rows, in order, into pages whose rows total at most ``budget``
    estimated tokens. A single row over budget gets a page of its own. Always
    returns at least one (possibly empty) page."""
    pages: list[list[ReviewRow]] = [[]]
    used = 0
    for row in rows:
        cost = review_row_tokens(row)
        if pages[-1] and used + cost > budget:
            pages.append([])
            used = 0
        pages[-1].append(row)
        used += cost
    return pages
