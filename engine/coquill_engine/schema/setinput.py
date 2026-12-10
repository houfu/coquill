"""Parsed ``set``/``start`` input body. FROZEN (DESIGN.md §10.1).

``job.setgrammar.parse_body`` turns raw bytes into a :class:`SetBody`;
``job.apply.apply_body`` applies it. Grammar in DESIGN.md §10.1.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coquill_engine.schema.job import ValueSource

#: ``index`` values with special meaning in :class:`ValuePath`.
APPEND = -1000  # ``[+]``: a new item
LAST = -1  # ``[-1]``: the last item (after any ``[+]`` earlier in this body)


@dataclass
class ValuePath:
    """``field``, ``field[i].attr``, ``field[+].attr``, ``field[-1].attr``.

    ``index`` is 1-based for addressed items, :data:`APPEND` or :data:`LAST`;
    None for scalars. ``attr`` is the item field; None for scalars or for the
    whole item (``!remove field[2]``).
    """

    field: str
    index: int | None = None
    attr: str | None = None

    def text(self) -> str:
        if self.index is None:
            return self.field
        idx = {APPEND: "+", LAST: "-1"}.get(self.index, str(self.index))
        return f"{self.field}[{idx}]" + (f".{self.attr}" if self.attr else "")


@dataclass
class SetLine:
    """One logical line. ``kind``: assign | pending | skip | unset | confirm |
    remove | ack | quote | role (start bodies only; ``value`` is the role) | invalid (a per-line grammar error, reported as rejected; ``value`` holds the reason). ``lineno`` is the 1-based line of the body where the
    logical line starts (multi-line values span several physical lines)."""

    lineno: int
    kind: str
    path: ValuePath | None
    value: str | None
    source: ValueSource
    raw: str


@dataclass
class SetBody:
    """``turn`` is None only for ``start`` bodies without ``!turn`` and for
    ``fill``. ``transport``: ``stdin`` | ``file``. ``empty``: zero logical lines
    (allowed for ``start``, which then only creates the job)."""

    turn: int | None
    lines: list[SetLine] = field(default_factory=list)
    body_sha256: str = ""
    transport: str = "stdin"
    empty: bool = False
    asked: list[str] = field(default_factory=list)  # from !asked
