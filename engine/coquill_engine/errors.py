"""Error taxonomy and exit codes (DESIGN.md §11). FROZEN: owned by no builder.

Every failure the engine reports is a :class:`CoquillError` subclass. Each class
carries a stable machine code (``E_*``) and an exit code. ``cli.main`` catches
them, turns them into a ``state: error`` response and exits with ``exit_code``.

A command that *succeeds with reservations* does not raise: it returns a
Response whose ``exit_code`` is set (``PARTIAL`` for a ``set`` with rejected
lines, ``INCOMPLETE`` for ``finish``/``fill`` with gaps). Raise only when the
command did not do its job.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Any


class ExitCode(IntEnum):
    """Process exit codes. Stable; documented in the template-language reference."""

    OK = 0
    INTERNAL = 1  # a bug, or a command not implemented yet
    USAGE = 2  # argparse / bad arguments
    INCOMPLETE = 3  # finish/fill/batch: required values, confirmations or acks missing
    PARTIAL = 4  # set/start: some lines applied, some rejected
    INPUT_REFUSED = 5  # whole body refused: encoding, truncation, turn conflict, size
    NOT_FOUND = 6  # template, job, workspace, field, file
    MODE = 7  # an authoring id given to an interview command, or the reverse
    LOCKED = 8  # job or workspace open elsewhere
    TEMPLATE_INVALID = (
        9  # lint errors, compile failure, drift type conflict, refused file
    )
    DEPENDENCY = 10  # lxml / docxtpl / python-docx missing for this operation
    RENDER_FAILED = 11  # strict render error or a failed post-render check
    STATE_CONFLICT = 12  # command not allowed in the job's / workspace's current state
    GATE_BLOCKED = (
        13  # authoring gate cannot pass; invariant check or freeze check failed
    )


class CoquillError(Exception):
    """Base class. ``code`` is a stable string; ``hint`` is one line of advice."""

    code: str = "E_INTERNAL"
    exit_code: ExitCode = ExitCode.INTERNAL

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details: dict[str, Any] = details or {}


# --- 1: internal -------------------------------------------------------------


class InternalError(CoquillError):
    code = "E_INTERNAL"
    exit_code = ExitCode.INTERNAL


class NotImplementedYet(CoquillError):
    """Raised by skeleton stubs. Builders delete the raise when they implement."""

    code = "E_NOT_IMPLEMENTED"
    exit_code = ExitCode.INTERNAL


# --- 2: usage ----------------------------------------------------------------


class UsageError(CoquillError):
    code = "E_USAGE"
    exit_code = ExitCode.USAGE


# --- 3: incomplete -----------------------------------------------------------


class IncompleteError(CoquillError):
    """Required values missing, pending, unconfirmed, or escalate rules unacked.

    ``details["gaps"]`` is a list of ``schema.response.Gap`` dicts.
    """

    code = "E_INCOMPLETE"
    exit_code = ExitCode.INCOMPLETE


# --- 5: input refused (nothing applied) --------------------------------------


class InputRefused(CoquillError):
    code = "E_INPUT_REFUSED"
    exit_code = ExitCode.INPUT_REFUSED


class EncodingRefused(InputRefused):
    """Body is not valid UTF-8, or contains U+FFFD / NUL."""

    code = "E_ENCODING"


class TruncatedInput(InputRefused):
    """Non-empty body without its final ``!end`` line."""

    code = "E_TRUNCATED"


class TurnConflict(InputRefused):
    """Same ``!turn n`` as an earlier call, different body."""

    code = "E_TURN_CONFLICT"


class BodyTooLarge(InputRefused):
    code = "E_BODY_TOO_LARGE"


class DuplicateKey(InputRefused):
    """A YAML mapping or JSON object gives one key twice (``yamlio.load``,
    ``yamlio.load_json``). ``key``, ``line`` (1-based, of the second
    occurrence; None for JSON, whose parser gives no position) and
    ``first_line`` are attributes and in ``details``; ``where`` names the file
    or body. In ``coquill.yaml`` the overlay loader reports it as lint error
    OVL015 instead."""

    code = "E_DUPLICATE_KEY"

    def __init__(
        self,
        key: str,
        line: int | None,
        first_line: int | None,
        *,
        where: str = "",
    ) -> None:
        place = f"{where}: " if where else ""
        at = f" (line {line}; first at line {first_line})" if line is not None else ""
        super().__init__(
            f"{place}`{key}` is given twice{at}; nothing was read",
            hint="give each key once: merge the two blocks into one",
            details={
                "key": key,
                "line": line,
                "first_line": first_line,
                "where": where,
            },
        )
        self.key = key
        self.line = line
        self.first_line = first_line
        self.where = where


class GrammarError(InputRefused):
    """A body-level grammar error (bad header, unterminated block)."""

    code = "E_GRAMMAR"


# --- 6: not found ------------------------------------------------------------


class NotFound(CoquillError):
    code = "E_NOT_FOUND"
    exit_code = ExitCode.NOT_FOUND


class TemplateNotFound(NotFound):
    code = "E_TEMPLATE_NOT_FOUND"


class JobNotFound(NotFound):
    code = "E_JOB_NOT_FOUND"


class WorkspaceNotFound(NotFound):
    code = "E_WORKSPACE_NOT_FOUND"


class FieldNotFound(NotFound):
    code = "E_FIELD_NOT_FOUND"


class FileMissing(NotFound):
    code = "E_FILE_NOT_FOUND"


# --- 7: mode -----------------------------------------------------------------


class ModeError(CoquillError):
    """An identifier of the other mode, e.g. ``set author/nda``."""

    code = "E_MODE"
    exit_code = ExitCode.MODE


# --- 8: locked ---------------------------------------------------------------


class LockedError(CoquillError):
    code = "E_LOCKED"
    exit_code = ExitCode.LOCKED


# --- 9: template invalid -----------------------------------------------------


class TemplateInvalid(CoquillError):
    """``details["findings"]`` holds the error-severity findings."""

    code = "E_TEMPLATE_INVALID"
    exit_code = ExitCode.TEMPLATE_INVALID


class CompileError(TemplateInvalid):
    code = "E_COMPILE"


class LintErrors(TemplateInvalid):
    code = "E_LINT"


class DriftConflict(TemplateInvalid):
    """Overlay and template disagree on a field's type (ENG-7)."""

    code = "E_DRIFT_TYPE"


class PackLayoutError(TemplateInvalid):
    """Zero or several template files, or a v3 Markdown/HTML template (ENG-9)."""

    code = "E_PACK_LAYOUT"


class RefusedDocument(TemplateInvalid):
    """Comments, tracked changes, encryption, old format, external template (ENG-15, ENG-18)."""

    code = "E_REFUSED_DOCUMENT"


class OverlayInvalid(TemplateInvalid):
    code = "E_OVERLAY"


# --- 10: dependency ----------------------------------------------------------


class DependencyMissing(CoquillError):
    """``details["missing"]`` lists module names; ``details["needed_for"]`` says why."""

    code = "E_DEPENDENCY"
    exit_code = ExitCode.DEPENDENCY


# --- 11: render failed -------------------------------------------------------


class RenderError(CoquillError):
    code = "E_RENDER"
    exit_code = ExitCode.RENDER_FAILED


class SandboxViolation(RenderError):
    """Jinja sandbox refused an operation. At compile time this becomes a lint error."""

    code = "E_SANDBOX"


class StructuralCheckFailed(RenderError):
    """ENG-17 post-render structural check found an error-severity problem."""

    code = "E_STRUCTURE"


class OutputCheckFailed(RenderError):
    """ENG-4 post-render check: leftover tags, blank residue."""

    code = "E_OUTPUT_CHECK"


# --- 12: state conflict ------------------------------------------------------


class StateConflict(CoquillError):
    code = "E_STATE"
    exit_code = ExitCode.STATE_CONFLICT


# --- 13: gate blocked --------------------------------------------------------


class GateBlocked(CoquillError):
    code = "E_GATE"
    exit_code = ExitCode.GATE_BLOCKED


class Gate1Blocked(GateBlocked):
    code = "E_GATE1"


class InvariantFailed(GateBlocked):
    code = "E_INVARIANT"


class TagRefused(GateBlocked):
    """AUT-5 fail-closed refusal: field result, range boundary, mixed formatting..."""

    code = "E_TAG_REFUSED"


class FreezeBlocked(GateBlocked):
    """AUT-8 / AUT-16: leak found, provenance missing, unexpected round-trip deviation."""

    code = "E_FREEZE"


ALL_ERRORS: tuple[type[CoquillError], ...] = (
    InternalError,
    NotImplementedYet,
    UsageError,
    IncompleteError,
    InputRefused,
    EncodingRefused,
    TruncatedInput,
    TurnConflict,
    BodyTooLarge,
    DuplicateKey,
    GrammarError,
    NotFound,
    TemplateNotFound,
    JobNotFound,
    WorkspaceNotFound,
    FieldNotFound,
    FileMissing,
    ModeError,
    LockedError,
    TemplateInvalid,
    CompileError,
    LintErrors,
    DriftConflict,
    PackLayoutError,
    RefusedDocument,
    OverlayInvalid,
    DependencyMissing,
    RenderError,
    SandboxViolation,
    StructuralCheckFailed,
    OutputCheckFailed,
    StateConflict,
    GateBlocked,
    Gate1Blocked,
    InvariantFailed,
    TagRefused,
    FreezeBlocked,
)


def not_implemented(what: str) -> NotImplementedYet:
    """Return the error a stub raises: ``raise not_implemented("set")``."""
    return NotImplementedYet(
        f"{what} is not implemented yet in this build of the engine",
        hint="This is a Stage 1 skeleton stub; see engine/DESIGN.md for its contract.",
    )
