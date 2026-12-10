"""Command line: argparse for every Stage 1 command, and dispatch.
FROZEN (DESIGN.md §11). Owned by no builder; a new flag goes through the
coordinator.

Fixed command prefix (R13): every call is
``python3 "${CLAUDE_SKILL_DIR}/scripts/coquill.py" <command> ...``. Options
always come *after* the command, values never travel in arguments (they go in
the body or an ``--in`` file), so one saved permission rule covers a session.

Standard library only at import time. Command modules are imported lazily.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import os
import sys
from typing import Callable

from coquill_engine import ENGINE_VERSION
from coquill_engine.errors import (
    CoquillError,
    ExitCode,
    InternalError,
    NotImplementedYet,
    UsageError,
)

#: command name (as typed) -> (module under coquill_engine.commands, mode)
COMMANDS: dict[str, tuple[str, str]] = {
    # interview mode (generation)
    "find": ("find", "admin"),
    "start": ("start", "interview"),
    "set": ("setvals", "interview"),
    "explain": ("explain", "interview"),
    "status": ("status", "interview"),
    "resume": ("resume", "interview"),
    "finish": ("finish", "interview"),
    "fill": ("fill", "interview"),
    "batch": ("batch", "interview"),
    "signoff": ("signoff", "interview"),
    "cancel": ("cancel", "interview"),
    "skip": ("skip", "interview"),
    "undo": ("undo", "interview"),
    "reopen": ("reopen", "interview"),
    "notice": ("notice", "admin"),
    "adapt": ("adapt", "interview"),
    # admin
    "doctor": ("doctor", "admin"),
    "purge": ("purge", "admin"),
    "lint": ("lint", "admin"),
    "test": ("packtest", "admin"),
    "migrate": ("migrate", "admin"),
    # authoring mode
    "adopt": ("adopt", "author"),
    "author intake": ("author_intake", "author"),
    "author extract": ("author_extract", "author"),
    "author propose": ("author_propose", "author"),
    "author decide": ("author_decide", "author"),
    "author tag": ("author_tag", "author"),
    "author verify": ("author_verify", "author"),
    "author redline": ("author_redline", "author"),
    "author accept": ("author_accept", "author"),
    "author enrich": ("author_enrich", "author"),
    "author prove": ("author_prove", "author"),
    "author freeze": ("author_freeze", "author"),
    "author status": ("author_status", "author"),
}


def _common() -> argparse.ArgumentParser:
    p = _Parser(add_help=False)
    p.add_argument(
        "--json", action="store_true", help="emit the coquill.response/1 JSON envelope"
    )
    p.add_argument(
        "--project", metavar="DIR", help="project folder (default: discovered)"
    )
    return p


def _in(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--in",
        dest="in_file",
        metavar="FILE",
        help="read the body from FILE instead of stdin",
    )


class _Parser(argparse.ArgumentParser):
    """argparse whose errors become a ``state: error`` response (exit 2)
    instead of a bare usage message: every response opens with its state."""

    def error(self, message: str):  # type: ignore[override]
        raise UsageError(message, hint=self.format_usage().strip())


def build_parser() -> argparse.ArgumentParser:
    common = _common()
    parser = _Parser(
        prog="coquill",
        description="CoQuill engine: document assembly from Word templates. "
        "Bodies are read from stdin (quoted here-document ending in !end) or --in FILE.",
    )
    parser.add_argument(
        "--version", action="version", version=f"coquill {ENGINE_VERSION}"
    )
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    def add(name: str, help_: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[common], help=help_, description=help_)

    # ---- interview -------------------------------------------------------
    p = add(
        "find", "rank templates for a request (body, or the request as an argument)"
    )
    p.add_argument(
        "request", nargs="?", help="the request (prefer the body: values never in argv)"
    )
    _in(p)
    p.add_argument("--limit", type=int, default=5)

    p = add("start", "create a job; body may carry values already known")
    p.add_argument("template", help="pack name or path")
    p.add_argument(
        "--from-job",
        metavar="JOB",
        help="copy matching values from another job (to confirm)",
    )
    _in(p)

    p = add(
        "adapt",
        "make a draft template from an earlier document (body: what to replace)",
    )
    p.add_argument("source", help="the earlier document: a .docx, .md or .txt file")
    _in(p)

    p = add("set", "record values from the user's latest message (body with !turn n)")
    p.add_argument("job")
    _in(p)

    p = add("explain", "the author's help text and the clause a field appears in")
    p.add_argument("job")
    p.add_argument("field")

    p = add("status", "open jobs, or a job's resume card")
    p.add_argument("job", nargs="?")
    p.add_argument(
        "--table", type=int, metavar="PAGE", help="page of the confirmation table"
    )
    p.add_argument(
        "--fields",
        type=int,
        metavar="PAGE",
        help="page of the field index (every reachable field, by name)",
    )

    p = add("resume", "import an attached job file and print its resume card")
    p.add_argument("job_file")
    p.add_argument(
        "--template", metavar="PATH", help="pack folder or .docx to bind the job to"
    )

    p = add("finish", "completeness check, strict render, checks, PDF, record")
    p.add_argument("job")
    p.add_argument(
        "--draft",
        action="store_true",
        help="render with visible [PENDING: ...] markers",
    )
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument(
        "--review-copy",
        action="store_true",
        help="also write a copy with filled values highlighted",
    )

    p = add("fill", "unattended: answers file in, document out (or the gaps)")
    p.add_argument("template")
    p.add_argument("--answers", required=True, metavar="FILE")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--no-pdf", action="store_true")

    p = add("batch", "unattended: one document per CSV row")
    p.add_argument("template")
    p.add_argument("--rows", required=True, metavar="FILE.csv")
    p.add_argument("--map", metavar="FILE.yaml", help="column -> field mapping")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--no-pdf", action="store_true")

    p = add(
        "signoff", "record the reviewer (body: by: <name>) and finalise the output name"
    )
    p.add_argument("job")
    p.add_argument("--by", metavar="NAME", help="reviewer (prefer the body)")
    _in(p)

    for name, help_ in (
        ("cancel", "abandon a job (the record is kept)"),
        ("reopen", "reopen a finished job as a new version"),
    ):
        p = add(name, help_)
        p.add_argument("job")

    p = add("undo", "revert the last applied set (idempotent with --turn)")
    p.add_argument("job")
    p.add_argument(
        "--turn", type=int, metavar="N", help="the turn to undo; a repeat is a no-op"
    )

    p = add("skip", "leave an optional field out")
    p.add_argument("job")
    p.add_argument("field")

    p = add("notice", "show or acknowledge the first-run notice")
    p.add_argument("--role", choices=("lawyer", "supervised", "self"))

    # ---- admin -----------------------------------------------------------
    add("doctor", "report the environment and what is missing")

    p = add("purge", "delete a job folder or an authoring workspace")
    p.add_argument("target", help="job id or author/<pack>")
    p.add_argument(
        "--yes", action="store_true", help="really delete (default: list only)"
    )

    p = add("lint", "lint a pack, or every pack in a folder with --all")
    p.add_argument("target", help="pack name or path, or a templates folder with --all")
    p.add_argument("--all", action="store_true")

    p = add("test", "run a pack's regression tests")
    p.add_argument("pack")

    p = add("migrate", "convert a v2/v3 config.yaml into coquill.yaml")
    p.add_argument("pack")
    p.add_argument("--write", action="store_true")
    p.add_argument(
        "--typed",
        action="store_true",
        help="keep v2 date/number types (changes v3 output)",
    )

    # ---- authoring -------------------------------------------------------
    p = add("adopt", "bring an existing tagged template into authoring at S5")
    p.add_argument("pack")
    _in(p)

    pa = add("author", "template development, stages S0-S7")
    asub = pa.add_subparsers(dest="author_command", metavar="<stage>")

    def aadd(name: str, help_: str, *, ws: bool = True) -> argparse.ArgumentParser:
        q = asub.add_parser(name, parents=[common], help=help_, description=help_)
        if ws:
            q.add_argument("workspace", help="author/<pack>")
        return q

    q = aadd(
        "intake", "S0: copy, hash and census the sources; record provenance", ws=False
    )
    q.add_argument("pack", help="name of the pack to create")
    q.add_argument("--source", action="append", required=True, metavar="FILE")
    q.add_argument(
        "--base", required=True, metavar="FILE", help="which source is the base"
    )
    _in(q)
    aadd("extract", "S1: paragraph model and signals")
    _in(
        aadd("propose", "S2: candidates (no body) or the model's proposals (YAML body)")
    )
    q = aadd("decide", "S3: the author's decisions (YAML body); --check runs Gate 1")
    q.add_argument("--check", action="store_true")
    _in(q)
    aadd("tag", "S4: tag a copy and run the invariant check")
    aadd("verify", "S4: re-run the invariant check")
    aadd("redline", "write the templating pass as tracked changes (AUT-13)")
    q = aadd("accept", "accept CoQuill's own changes from the redline")
    q.add_argument("--redline", metavar="FILE")
    _in(aadd("enrich", "S5: overlay draft (YAML body), compile, lint, question table"))
    _in(aadd("prove", "S6: round trip against each source (YAML answers body)"))
    q = aadd("freeze", "S7: Gate 2 sign-off (body: by: <name>)")
    q.add_argument("--version", required=True, dest="pack_version", metavar="X.Y.Z")
    _in(q)
    q = asub.add_parser("status", parents=[common], help="stages and next action")
    q.add_argument("workspace", nargs="?")
    return parser


def _command_key(args: argparse.Namespace) -> str:
    if args.command == "author":
        if not getattr(args, "author_command", None):
            raise UsageError(
                "author needs a stage: intake, extract, propose, decide, tag, "
                "verify, redline, accept, enrich, prove, freeze, status"
            )
        return f"author {args.author_command}"
    return args.command


def _load(module: str) -> Callable:
    mod = importlib.import_module(f"coquill_engine.commands.{module}")
    return mod.run


def _now() -> dt.datetime:
    fixed = os.environ.get("COQUILL_NOW")
    if fixed:
        return dt.datetime.fromisoformat(fixed.replace("Z", "+00:00"))
    return dt.datetime.now(dt.timezone.utc)


def _make_context(args: argparse.Namespace, argv: list[str]):
    from coquill_engine.context import RunContext
    from coquill_engine.paths import discover

    try:
        paths = discover(getattr(args, "project", None))
    except NotImplementedYet:  # skeleton: paths.discover not built yet
        paths = None
    return RunContext(
        paths=paths, now=_now(), stdin=sys.stdin.buffer, json=bool(args.json), argv=argv
    )


def _emit_error(err: CoquillError, *, as_json: bool, command: str, mode: str) -> int:
    from coquill_engine.schema.common import Mode
    from coquill_engine.schema.response import ErrorInfo, Response, State

    resp = Response(
        state=State.ERROR,
        mode=Mode(mode),
        command=command,
        exit_code=int(err.exit_code),
        error=ErrorInfo(
            code=err.code, message=err.message, hint=err.hint, details=err.details
        ),
    )
    _emit(resp, as_json=as_json)
    return int(err.exit_code)


def _emit(resp, *, as_json: bool) -> None:
    from coquill_engine.protocol import jsonfmt, text

    if as_json:
        out = jsonfmt.format_json(resp)
    else:
        try:
            out = text.format_text(resp)
        except NotImplementedYet:
            if resp.error is not None:
                out = text.format_error_minimal(
                    resp.error.code,
                    resp.error.message,
                    resp.error.hint,
                    resp.mode.value,
                )
            else:
                out = f"state: {resp.state.value}  mode: {resp.mode.value}\n(text formatter not built; use --json)\n"
    sys.stdout.write(out)
    sys.stdout.flush()


def _guess_command(argv: list[str]) -> str:
    words = [a for a in argv if not a.startswith("-")]
    if words[:1] == ["author"] and len(words) > 1 and f"author {words[1]}" in COMMANDS:
        return f"author {words[1]}"
    return (
        words[0]
        if words and words[0] in COMMANDS
        else (words[0] if words else "coquill")
    )


def _guess_mode(argv: list[str]) -> str:
    return COMMANDS.get(_guess_command(argv), ("", "admin"))[1]


def main(argv: list[str] | None = None) -> int:
    """Parse, dispatch, print one response, return the exit code."""
    if argv is None:
        argv = sys.argv[1:]
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse: --help/--version exit 0
        return int(exc.code or 0)
    except UsageError as err:
        return _emit_error(
            err,
            as_json="--json" in argv,
            command=_guess_command(argv),
            mode=_guess_mode(argv),
        )
    if not args.command:
        err = UsageError("no command given", hint=parser.format_usage().strip())
        return _emit_error(
            err, as_json="--json" in argv, command="coquill", mode="admin"
        )
    as_json = bool(getattr(args, "json", False))
    try:
        key = _command_key(args)
    except UsageError as err:
        return _emit_error(err, as_json=as_json, command="author", mode="author")
    module, mode = COMMANDS[key]
    try:
        run = _load(module)
        ctx = _make_context(args, argv)
        resp = run(args, ctx)
    except CoquillError as err:
        return _emit_error(err, as_json=as_json, command=key, mode=mode)
    except KeyboardInterrupt:
        raise
    except (
        Exception
    ) as exc:  # noqa: BLE001 - last resort: never a traceback to the model
        err = InternalError(
            f"{type(exc).__name__}: {exc}",
            hint="This is a bug in the engine; please report it.",
        )
        return _emit_error(err, as_json=as_json, command=key, mode=mode)
    _emit(resp, as_json=as_json)
    return int(resp.exit_code)
