"""``doctor`` (admin mode). Owner: WP-L.

``doctor``: environment report (ENG-12): python, engine, archive or source, vendored versions, lxml/docx/docxtpl, soffice, folder connected/scratch, writable dirs, timezone, v3 leftovers (ENG-9 message), notice. Exit 0 / 10 when Word templates cannot be read.

Every check is a ``CheckResult`` in ``DoctorReport.checks`` (``ok``, ``warn``,
``fail``); a missing library names itself and what it stops ("lxml is not
available: Word templates cannot be read"). The command never raises for
what it finds: it returns ``state: info`` with exit 10 (DEPENDENCY) when Word
templates cannot be read or rendered, 9 (TEMPLATE_INVALID, as ``lint``)
when a pack in the library is refused (ENG-9: a v3 Markdown/HTML pack, no or
several .docx files), else 0.
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
from pathlib import Path

from coquill_engine.context import RunContext
from coquill_engine.schema.common import Mode
from coquill_engine.schema.response import CheckResult, DoctorReport, Response, State

_NEEDED_FOR = {
    "lxml": "Word templates cannot be read or rendered",
    "docx": "Word documents cannot be rendered (python-docx)",
    "docxtpl": "Word documents cannot be rendered (docxtpl)",
}


def _version(module: str) -> str | None:
    try:
        mod = __import__(module)
    except Exception:  # noqa: BLE001 - any import failure is "missing"
        return None
    for attr in ("__version__", "VERSION"):
        try:
            value = getattr(mod, attr, None)
        except Exception:  # noqa: BLE001 - e.g. markupsafe asks package metadata
            value = None
        if value:
            return str(value)
    return "vendored"


def _origin() -> str:
    import coquill_engine

    where = str(Path(coquill_engine.__file__))
    return "archive" if ".pyz" in where else "source"


def _writable(path: Path) -> bool:
    probe = path
    while not probe.exists():
        if probe.parent == probe:
            return False
        probe = probe.parent
    return os.access(probe, os.W_OK)


def _timezone() -> CheckResult:
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo("Asia/Singapore")
        return CheckResult("timezone", "ok", "zoneinfo has Asia/Singapore")
    except Exception:  # noqa: BLE001
        return CheckResult(
            "timezone", "warn", "no time zone data: a fixed UTC+8 offset is used"
        )


def _packs(paths) -> list[CheckResult]:
    """Each pack in the template library: refused layouts (v3 Markdown/HTML,
    several or no .docx) with the ENG-9 message."""
    from coquill_engine.template.pack import choose_template, list_packs

    out: list[CheckResult] = []
    for d in paths.template_search:
        try:
            children = sorted(p for p in Path(d).iterdir() if p.is_dir())
        except OSError:
            continue
        listed = {p.resolve() for p in list_packs([d])}
        for child in children:
            if child.name.startswith("."):
                continue
            template, findings = choose_template(child)
            errors = [f for f in findings if f.severity.value == "error"]
            if errors:
                out.append(
                    CheckResult(
                        f"pack {child.name}",
                        "fail",
                        "; ".join(f"{f.code} {f.message}" for f in errors),
                    )
                )
            elif template is not None and child.resolve() in listed:
                out.append(CheckResult(f"pack {child.name}", "ok", template.name))
    return out


def run(args: argparse.Namespace, ctx: RunContext) -> Response:
    from coquill_engine import ENGINE_VERSION
    from coquill_engine.word import adapter, pdf

    report = DoctorReport()
    checks = report.checks
    checks.append(
        CheckResult(
            "python",
            "ok" if sys.version_info >= (3, 11) else "fail",
            f"{platform.python_version()} ({sys.executable})",
        )
    )
    checks.append(CheckResult("engine", "ok", f"{ENGINE_VERSION} from {_origin()}"))
    for mod, label in (
        ("jinja2", "Jinja2"),
        ("markupsafe", "MarkupSafe"),
        ("yaml", "PyYAML"),
    ):
        v = _version(mod)
        checks.append(
            CheckResult(
                label.lower(),
                "ok" if v else "fail",
                f"{label} {v}" if v else f"{label} is not available",
            )
        )

    av = adapter.available()
    for mod in ("lxml", "docx", "docxtpl"):
        if mod in av.missing:
            checks.append(
                CheckResult(mod, "fail", f"{mod} is not available: {_NEEDED_FOR[mod]}")
            )
        elif str(av.versions.get(mod, "")).startswith("present (needs "):
            needs = str(av.versions[mod])[len("present (needs ") : -1]
            checks.append(
                CheckResult(
                    mod,
                    "fail",
                    f"{mod} is installed but cannot load without {needs}: "
                    f"{_NEEDED_FOR[mod]}",
                )
            )
        else:
            checks.append(CheckResult(mod, "ok", av.versions.get(mod)))
    report.can_read_word = av.can_read
    report.can_render = av.can_render
    if not av.can_read:
        checks.append(
            CheckResult(
                "word",
                "fail",
                "Word templates cannot be read: missing " + ", ".join(av.missing),
            )
        )

    soffice = pdf.find_soffice()
    report.can_pdf = soffice is not None
    checks.append(
        CheckResult(
            "soffice",
            "ok" if soffice else "warn",
            soffice
            or "LibreOffice is not installed: no PDF; the Word output is unaffected",
        )
    )
    checks.append(_timezone())

    paths = ctx.paths
    if paths is None:
        checks.append(CheckResult("folder", "fail", "no project folder found"))
    else:
        from coquill_engine.paths import SCRATCH_MARKER

        report.root = str(paths.root)
        report.folder = "connected" if paths.connected else "scratch"
        marker = (paths.state / SCRATCH_MARKER).exists()
        checks.append(
            CheckResult(
                "folder",
                "ok",
                (
                    f"connected: {paths.root}"
                    if paths.connected
                    else f"scratch (no connected folder; job files are delivered "
                    f"at each stage): {paths.root}"
                )
                + ("; scratch marker present" if marker else ""),
            )
        )
        for name, d in (("output", paths.output), ("state", paths.state)):
            checks.append(
                CheckResult(
                    f"writable {name}",
                    "ok" if _writable(d) else "fail",
                    str(d),
                )
            )
        checks.extend(_packs(paths))
        try:
            from coquill_engine.job.notices import current_ack

            ack = current_ack(paths)
            checks.append(
                CheckResult(
                    "notice",
                    "ok" if ack else "warn",
                    (
                        f"acknowledged ({ack.role}, {ack.at})"
                        if ack
                        else "not acknowledged yet: the first start shows it"
                    ),
                )
            )
        except Exception:  # noqa: BLE001 - notices not built yet
            checks.append(CheckResult("notice", "skip", "notice check unavailable"))

    refused = [c for c in checks if c.name.startswith("pack ") and c.status == "fail"]
    if not (report.can_read_word and report.can_render):
        exit_code = 10
    elif refused:
        exit_code = 9  # ENG-9: a refused pack, the code lint uses
    else:
        exit_code = 0
    return Response(
        state=State.INFO,
        mode=Mode.ADMIN,
        command="doctor",
        exit_code=exit_code,
        payload=report,
    )
