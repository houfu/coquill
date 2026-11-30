"""The ``set`` input grammar: transports, decoding, parsing (DESIGN.md §10.1).
Owner: WP-F (set grammar & apply). Stdlib only.

Callers (the ``start``/``set``/``fill`` commands) do::

    raw, transport = read_body(ctx.stdin, args.in_file, inbox=inbox)
    body = parse_body(decode(raw), require_turn=True)
    body.transport = transport            # parse_body cannot know it
    ... apply ...
    consume_inbox_file(args.in_file, inbox)   # after a successful parse

``decode`` and ``parse_body`` raise ``InputRefused`` subclasses (exit 5,
nothing applied) for body-level problems; everything that concerns one line
only becomes a ``SetLine(kind="invalid")`` that ``apply`` reports as rejected.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import BinaryIO

from coquill_engine.errors import (
    BodyTooLarge,
    EncodingRefused,
    FileMissing,
    GrammarError,
    TruncatedInput,
)
from coquill_engine.schema.job import SourceKind, ValueSource
from coquill_engine.schema.setinput import APPEND, LAST, SetBody, SetLine, ValuePath

MAX_BODY_BYTES = 2_000_000
HEREDOC_ADVICE_BYTES = 8_000  # above this, responses advise --in

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_PATH_RE = re.compile(
    rf"(?P<field>{_NAME})(?:\[(?P<index>\+|-1|-?[0-9]+)\](?:\.(?P<attr>{_NAME}))?)?"
)
_TERMINATOR_RE = re.compile(r"COQUILL_END[A-Za-z0-9_]*")
_TURN_RE = re.compile(r"!turn[ \t]+([0-9]+)[ \t]*")
_RULE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
_JOB_REF_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-/]*")
_DIRECTIVES = (
    "turn",
    "end",
    "from",
    "quote",
    "pending",
    "skip",
    "unset",
    "confirm",
    "remove",
    "ack",
    "asked",
)
_ENCODING_HINT = (
    "save the body as UTF-8 (no UTF-16) and send it with --in "
    "<job folder>/inbox/<file>"
)


# --------------------------------------------------------------- transports


def read_body(
    stdin: BinaryIO, in_file: Path | None, *, inbox: Path | None
) -> tuple[bytes, str]:
    """Return (raw bytes, transport). ``--in`` wins over stdin. A file inside
    ``inbox`` is deleted after a successful parse (by the caller, via
    :func:`consume_inbox_file`); files elsewhere are never deleted. stdin that
    is a TTY reads as empty."""
    if in_file is not None:
        path = Path(in_file)
        if not path.is_file():
            raise FileMissing(
                f"--in file not found: {path}",
                hint="write the body into the job's inbox folder, then pass its path",
            )
        size = path.stat().st_size
        if size > MAX_BODY_BYTES:
            raise BodyTooLarge(
                f"body is {size:,} bytes; the limit is {MAX_BODY_BYTES:,}",
                hint="split the values over several set calls",
            )
        return path.read_bytes(), "file"
    if stdin is None:
        return b"", "stdin"
    isatty = getattr(stdin, "isatty", None)
    try:
        if isatty is not None and isatty():
            return b"", "stdin"
    except (ValueError, OSError):  # closed stream
        return b"", "stdin"
    data = stdin.read(MAX_BODY_BYTES + 1)
    if isinstance(data, str):  # a text stream slipped through: keep the bytes
        data = data.encode("utf-8", "surrogateescape")
    return data or b"", "stdin"


def decode(raw: bytes) -> str:
    """Strict UTF-8 (BOM stripped; CRLF -> LF; a lone CR stays data). EncodingRefused on invalid
    UTF-8, NUL or U+FFFD. BodyTooLarge above MAX_BODY_BYTES."""
    if len(raw) > MAX_BODY_BYTES:
        raise BodyTooLarge(
            f"body is over {MAX_BODY_BYTES:,} bytes",
            hint="split the values over several set calls",
        )
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise EncodingRefused(
            "the body is UTF-16 (PowerShell's default for files); nothing was applied",
            hint=_ENCODING_HINT,
        )
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise EncodingRefused(
            f"the body is not valid UTF-8 (byte {exc.start}); nothing was applied",
            hint=_ENCODING_HINT,
        ) from None
    if "\x00" in text:
        raise EncodingRefused(
            "the body contains NUL characters (UTF-16 without a byte-order "
            "mark?); nothing was applied",
            hint=_ENCODING_HINT,
        )
    if "�" in text:
        raise EncodingRefused(
            "the body contains U+FFFD, a character lost in an earlier "
            "conversion; nothing was applied",
            hint=_ENCODING_HINT,
        )
    if "﻿" in text[:1]:  # a second BOM after the first
        text = text.lstrip("﻿")
    # Line structure comes from LF only. CRLF is one line end; a lone CR
    # (and form feed, vertical tab, U+0085, U+2028, U+2029) is data inside
    # the value, normalised by field type later, never a line break: a
    # pasted document must not be able to add lines (GEN-15, PRD rule 9).
    return text.replace("\r\n", "\n")


def consume_inbox_file(path: Path | None, inbox: Path | None) -> None:
    """Delete ``path`` when it sits inside ``inbox`` (the only place the model
    writes bodies). Anything elsewhere is left alone."""
    if path is None or inbox is None:
        return
    try:
        p = Path(path).resolve()
        box = Path(inbox).resolve()
    except OSError:
        return
    if p == box or box not in p.parents:
        return
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def terminator_for(job_uid: str) -> str:
    """``COQUILL_END_`` + first 4 chars of base32(job_uid bytes)."""
    return "COQUILL_END_" + base64.b32encode(bytes.fromhex(job_uid)).decode()[:4]


# ------------------------------------------------------------------ parsing


def parse_source(text: str) -> ValueSource | None:
    """``user`` | ``suggested`` | ``default`` | ``answers[:ref]`` |
    ``file:<name>`` | ``tool:<name>`` | ``job:<id>``; None when unreadable."""
    s = text.strip()
    if s in ("user", "suggested", "default"):
        return ValueSource(SourceKind(s))
    kind, sep, ref = s.partition(":")
    ref = ref.strip()
    if kind == "answers":
        return ValueSource(SourceKind.ANSWERS, ref or None)
    if not sep or not ref:
        return None
    if kind == "file":
        return ValueSource(SourceKind.FILE, ref)
    if kind == "tool" and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:\-]*", ref):
        return ValueSource(SourceKind.TOOL, ref)
    if kind == "job" and _JOB_REF_RE.fullmatch(ref):
        return ValueSource(SourceKind.JOB, ref)
    return None


def parse_path(text: str) -> tuple[ValuePath | None, str | None]:
    """(path, None) or (None, reason)."""
    t = text.strip()
    m = _PATH_RE.fullmatch(t)
    if m is None:
        if not t:
            return None, "no field name before ':'"
        if not t.isascii():
            return None, "field names use ASCII letters, digits and _"
        return None, f"not a field path: {t!r}"
    idx_text = m.group("index")
    if idx_text is None:
        return ValuePath(m.group("field")), None
    if idx_text == "+":
        index = APPEND
    elif idx_text == "-1":
        index = LAST
    else:
        index = int(idx_text)
        if index < 1:
            return None, "items are numbered from 1 (use [+] to add, [-1] for the last)"
    return ValuePath(m.group("field"), index, m.group("attr")), None


def _copy(src: ValueSource) -> ValueSource:
    return ValueSource(src.kind, src.ref, src.quote)


class _Parser:
    def __init__(self, text: str, default_source: str) -> None:
        self.lines = text.split("\n")
        src = parse_source(default_source)
        if src is None:
            raise ValueError(f"bad default source {default_source!r}")
        self.source: ValueSource | None = src
        self.bad_from: int | None = None
        self.out: list[SetLine] = []
        self.asked: list[str] = []

    # -- helpers
    def invalid(
        self, lineno: int, raw: str, reason: str, path: ValuePath | None = None
    ) -> None:
        self.out.append(
            SetLine(lineno, "invalid", path, reason, self.current_source(), raw)
        )

    def current_source(self) -> ValueSource:
        return _copy(self.source) if self.source else ValueSource(SourceKind.USER)

    def block(self, i: int) -> tuple[str, int]:
        """Read an indented block starting after line ``i``; return (text,
        next line index)."""
        parts: list[str] = []
        j = i + 1
        while j < len(self.lines):
            line = self.lines[j]
            if line.startswith("  "):
                parts.append(line[2:])
            elif line.strip() == "":
                parts.append("")
            else:
                break
            j += 1
        # trailing blank lines are the gap before the next line, not content
        while parts and parts[-1].strip() == "":
            parts.pop()
        return "\n".join(parts), j

    def value_after_colon(self, i: int, rest: str) -> tuple[str, int]:
        """``rest`` is what follows the first ':'. Returns (text, next i)."""
        if rest.strip() == "|":
            return self.block(i)
        if rest.startswith(" "):
            return rest[1:], i + 1
        return rest, i + 1

    # -- main loop
    def run(self, start: int) -> int | None:
        """Parse from line index ``start``; return the index of ``!end`` or
        None when it is missing."""
        i = start
        n = len(self.lines)
        while i < n:
            raw = self.lines[i]
            lineno = i + 1
            if _TERMINATOR_RE.fullmatch(raw.strip()) and not raw.startswith(" "):
                raise GrammarError(
                    f"line {lineno} is a here-document terminator ({raw.strip()}) "
                    "inside the body; nothing was applied",
                    hint="indent pasted text as a block (name: |), or send it with --in",
                )
            if raw.strip() == "":
                i += 1
                continue
            if raw.startswith("!"):
                word = re.match(r"!([A-Za-z_]*)", raw).group(1)  # type: ignore[union-attr]
                if word == "end" and raw.rstrip() == "!end":
                    return i
                i = self.directive(i, word, raw)
                continue
            i = self.assign(i, raw)
        return None

    def assign(self, i: int, raw: str) -> int:
        lineno = i + 1
        head, colon, rest = raw.partition(":")
        if not colon:
            self.invalid(
                lineno,
                raw,
                "no ':' (write name: value; a pasted paragraph goes in a "
                "block, name: | with each line indented two spaces)",
            )
            return i + 1
        path, why = parse_path(head)
        value, nxt = self.value_after_colon(i, rest)
        raw_all = "\n".join(self.lines[i:nxt])
        if path is None:
            self.invalid(lineno, raw_all, why or "bad path", ValuePath(head.strip()))
            return nxt
        if self.source is None:
            self.invalid(
                lineno,
                raw_all,
                f"follows an unreadable !from on line {self.bad_from}",
                path,
            )
            return nxt
        self.out.append(
            SetLine(lineno, "assign", path, value, self.current_source(), raw_all)
        )
        return nxt

    def directive(self, i: int, word: str, raw: str) -> int:
        lineno = i + 1
        arg = raw[len(word) + 1 :]
        if arg and not arg[0].isspace():
            word, arg = "", raw  # e.g. "!turn4" or "!pending:" -> unknown
        arg = arg.strip() if word not in ("quote",) else arg.lstrip()
        if word not in _DIRECTIVES:
            self.invalid(
                lineno,
                raw,
                f"unknown directive {raw.split()[0]!r} (known: "
                + ", ".join("!" + d for d in _DIRECTIVES)
                + ")",
            )
            return i + 1
        if word == "turn":
            self.invalid(lineno, raw, "!turn belongs on the first line only")
            return i + 1
        if word == "end":
            self.invalid(lineno, raw, "!end takes nothing after it")
            return i + 1
        if word == "from":
            src = parse_source(arg)
            if src is None:
                self.source = None
                self.bad_from = lineno
                self.invalid(
                    lineno,
                    raw,
                    "unknown source (user, suggested, default, file:<name>, "
                    "tool:<name>, job:<id>); the lines after it are refused",
                )
            else:
                self.source = src
                self.bad_from = None
            return i + 1
        if word == "asked":
            names = [a.strip() for a in arg.split(",") if a.strip()]
            bad = [a for a in names if not re.fullmatch(_NAME, a)]
            if bad or not names:
                self.invalid(lineno, raw, "!asked takes field names separated by ','")
            else:
                self.asked.extend(names)
            return i + 1
        if word == "ack":
            rule, colon, text = arg.partition(":")
            rule = rule.strip()
            if not _RULE_RE.fullmatch(rule):
                self.invalid(
                    lineno, raw, "!ack takes a rule id, then ': the user's words'"
                )
                return i + 1
            self.out.append(
                SetLine(
                    lineno,
                    "ack",
                    ValuePath(rule),
                    text[1:] if text.startswith(" ") else (text or None),
                    self.current_source(),
                    raw,
                )
            )
            return i + 1
        if word == "quote":
            head, colon, rest = arg.partition(":")
            if not colon:
                self.invalid(lineno, raw, "!quote takes path: the user's words")
                return i + 1
            path, why = parse_path(head)
            text, nxt = self.value_after_colon(i, rest)
            raw_all = "\n".join(self.lines[i:nxt])
            if path is None:
                self.invalid(
                    lineno, raw_all, why or "bad path", ValuePath(head.strip())
                )
                return nxt
            if not text.strip():
                self.invalid(lineno, raw_all, "!quote needs the user's words", path)
                return nxt
            self.out.append(
                SetLine(lineno, "quote", path, text, self.current_source(), raw_all)
            )
            return nxt
        if word == "pending":
            head, colon, reason = arg.partition(":")
            path, why = parse_path(head)
            if path is None:
                self.invalid(lineno, raw, why or "bad path", ValuePath(head.strip()))
                return i + 1
            reason = reason.strip() or None
            self.out.append(
                SetLine(lineno, "pending", path, reason, self.current_source(), raw)
            )
            return i + 1
        # skip, unset, confirm, remove: a path and nothing else
        path, why = parse_path(arg)
        if path is None:
            self.invalid(
                lineno,
                raw,
                (why or "bad path") + f" (!{word} takes a path only)",
                ValuePath(arg.split(":")[0].strip()) if arg else None,
            )
            return i + 1
        if word == "remove" and (path.index is None or path.attr is not None):
            self.invalid(
                lineno, raw, "!remove takes list[n], e.g. !remove milestones[2]", path
            )
            return i + 1
        if word == "remove" and path.index == APPEND:
            self.invalid(lineno, raw, "!remove takes an item number, not [+]", path)
            return i + 1
        if word != "remove" and path.index is not None and path.attr is None:
            self.invalid(
                lineno, raw, f"!{word} takes a value path such as list[1].field", path
            )
            return i + 1
        self.out.append(SetLine(lineno, word, path, None, self.current_source(), raw))
        return i + 1


def parse_body(
    text: str, *, require_turn: bool, default_source: str = "user"
) -> SetBody:
    """Parse the grammar. Body-level errors (TruncatedInput, GrammarError) refuse
    everything; per-line problems become SetLine(kind="invalid") entries that
    ``apply`` reports as rejected lines.

    ``body_sha256`` is over ``text`` as given (already LF-normalised and
    BOM-stripped by :func:`decode`). ``transport`` is left at its default: the
    caller sets it from :func:`read_body`."""
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    p = _Parser(text, default_source)
    lines = p.lines
    first = next((k for k, ln in enumerate(lines) if ln.strip()), None)
    if first is None:
        if require_turn:
            raise GrammarError(
                "the body is empty; it must start with !turn <n> and end with !end",
                hint="one set per user message: !turn <n>, the values, !end",
            )
        return SetBody(turn=None, body_sha256=sha, empty=True)

    turn: int | None = None
    start = first
    head = lines[first]
    if head.startswith("!turn"):
        m = _TURN_RE.fullmatch(head.rstrip())
        if m is None or int(m.group(1)) < 1:
            raise GrammarError(
                f"line {first + 1}: !turn takes a whole number from 1, got {head!r}",
                hint="count the user's messages: !turn 1, !turn 2, ...",
            )
        turn = int(m.group(1))
        start = first + 1
    elif require_turn:
        raise GrammarError(
            "the body must start with !turn <n>; nothing was applied",
            hint="count the user's messages: !turn 1, !turn 2, ...",
        )

    end = p.run(start)
    if end is None:
        if turn is None and not p.out and not p.asked:
            # only blank lines: an empty start body
            return SetBody(turn=None, body_sha256=sha, empty=True)
        raise TruncatedInput(
            "the body has no final !end line, so it was cut short (a here-"
            "document ended early?); nothing was applied",
            hint="end the body with !end; send long or pasted text with --in",
        )
    for k in range(end + 1, len(lines)):
        if lines[k].strip():
            if _TERMINATOR_RE.fullmatch(lines[k].strip()):
                raise GrammarError(
                    f"line {k + 1} is a here-document terminator after !end; "
                    "nothing was applied",
                    hint="the terminator goes on the shell line, not in the body",
                )
            raise GrammarError(
                f"line {k + 1} comes after !end; nothing was applied",
                hint="!end must be the last line of the body",
            )
    body = SetBody(turn=turn, lines=p.out, body_sha256=sha, asked=p.asked)
    body.empty = not p.out
    return body
