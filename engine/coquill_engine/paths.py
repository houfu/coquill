"""Project folder discovery and well-known locations (GEN-14). Owner: WP-E.
Stdlib only.

Root = ``--project`` > ``$COQUILL_PROJECT`` > nearest ancestor of cwd holding
``templates/``, ``output/`` or ``authoring/`` > cwd. The root is *connected*
when it holds ``templates/`` or an existing ``output/`` *and* has no
``.coquill/scratch`` marker; otherwise *scratch* (no folder: job files are
delivered to the user at each stage end). The first command that finds a
scratch root writes the marker, so the decision survives ``start`` creating
``output/`` (DESIGN.md §9.9). Once ``templates/`` holds at least one pack (a
folder holding a ``.docx`` or ``coquill.yaml``) the root is connected again
and the marker is removed: a user who adds templates leaves deliver-the-file
mode.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

JOB_ID_RE = r"^[a-z0-9][a-z0-9_]*_\d{4}-\d{2}-\d{2}_\d{2,}$"  # slug is lower-case
WORKSPACE_ID_RE = r"^author/[A-Za-z0-9][A-Za-z0-9_.-]*$"  # folder name as is


@dataclass
class ProjectPaths:
    root: Path
    connected: bool
    templates: Path  # <root>/templates
    output: Path  # <root>/output
    authoring: Path  # <root>/authoring
    state: Path  # <root>/.coquill (notice ack, cache fallback, scratch marker)
    inbox: Path  # <root>/.coquill/inbox: --in files for jobless bodies
    template_search: list[Path] = field(
        default_factory=list
    )  # templates/, then bundled examples


SCRATCH_MARKER = "scratch"  # <root>/.coquill/scratch
_MARKS = ("templates", "output", "authoring")


def _find_root(project: str | None, cwd: Path | None) -> Path:
    if project:
        return Path(project).expanduser().resolve()
    env = os.environ.get("COQUILL_PROJECT")
    if env:
        return Path(env).expanduser().resolve()
    start = (cwd or Path.cwd()).resolve()
    for candidate in (start, *start.parents):
        if any((candidate / mark).is_dir() for mark in _MARKS):
            return candidate
    return start


def _has_pack(templates: Path) -> bool:
    try:
        folders = sorted(p for p in templates.iterdir() if p.is_dir())
    except OSError:
        return False
    for folder in folders:
        if folder.name.startswith("."):
            continue
        if (folder / "coquill.yaml").is_file():
            return True
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        if any(
            n.lower().endswith(".docx") and not n.startswith(("~$", ".")) for n in names
        ):
            return True
    return False


def discover(project: str | None, *, cwd: Path | None = None) -> ProjectPaths:
    """Find the root and decide connected vs scratch (module docstring).

    Writing the scratch marker is best effort: an unwritable root still gets
    ``connected=False`` for this call, it just is not remembered. A root that
    does not exist (a mistyped ``--project``) is never created."""
    root = _find_root(project, cwd)
    state = root / ".coquill"
    templates = root / "templates"
    output = root / "output"
    marker = state / SCRATCH_MARKER
    if marker.exists() and _has_pack(templates):
        try:
            marker.unlink()
        except OSError:
            pass
    connected = (templates.is_dir() or output.is_dir()) and not marker.exists()
    if not connected and root.is_dir() and not marker.exists():
        try:
            from coquill_engine import util

            util.atomic_write(
                marker,
                b"No connected folder: CoQuill delivers the job file at each stage.\n",
            )
        except OSError:
            pass
    return ProjectPaths(
        root=root,
        connected=connected,
        templates=templates,
        output=output,
        authoring=root / "authoring",
        state=state,
        inbox=state / "inbox",
        template_search=[templates],
    )


def job_dir(paths: ProjectPaths, job_id: str) -> Path:
    return paths.output / job_id


def job_file(paths: ProjectPaths, job_id: str) -> Path:
    return paths.output / job_id / f"{job_id}.job.json"


def workspace_dir(paths: ProjectPaths, workspace_id: str) -> Path:
    return paths.authoring / workspace_id.split("/", 1)[1]


def pack_slug(pack_name: str) -> str:
    """Job-id prefix for a pack folder name: lower-case, every run of
    characters outside ``[a-z0-9]`` becomes one ``_``, stripped of ``_`` at
    the ends (``Bonterms_Mutual_NDA`` -> ``bonterms_mutual_nda``). A name
    with no such character at all gives ``job``."""
    slug = re.sub(r"[^a-z0-9]+", "_", pack_name.lower()).strip("_")
    return slug or "job"


def classify_id(identifier: str) -> str:
    """``job`` | ``workspace`` | ``invalid``. Commands of one mode given the
    other kind raise ModeError naming the right command family."""
    if not isinstance(identifier, str):
        return "invalid"
    if re.fullmatch(JOB_ID_RE.strip("^$"), identifier):
        return "job"
    if re.fullmatch(WORKSPACE_ID_RE.strip("^$"), identifier):
        return "workspace"
    return "invalid"
