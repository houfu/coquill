"""Project folder discovery and well-known locations (GEN-14). Owner: WP-E.
Stdlib only.

Root = ``--project`` > ``$COQUILL_PROJECT`` > nearest ancestor of cwd holding
``templates/``, ``output/`` or ``authoring/`` > cwd. The root is *connected*
when it holds ``templates/`` or an existing ``output/`` *and* has no
``.coquill/scratch`` marker; otherwise *scratch* (no folder: job files are
delivered to the user at each stage end). The first command that finds a
scratch root writes the marker, so the decision survives ``start`` creating
``output/`` (DESIGN.md §9.9).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from coquill_engine.errors import not_implemented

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


def discover(project: str | None, *, cwd: Path | None = None) -> ProjectPaths:
    raise not_implemented("paths.discover")


def job_dir(paths: ProjectPaths, job_id: str) -> Path:
    return paths.output / job_id


def job_file(paths: ProjectPaths, job_id: str) -> Path:
    return paths.output / job_id / f"{job_id}.job.json"


def workspace_dir(paths: ProjectPaths, workspace_id: str) -> Path:
    return paths.authoring / workspace_id.split("/", 1)[1]


def pack_slug(pack_name: str) -> str:
    """Job-id prefix for a pack folder name: lower-case, every run of
    characters outside ``[a-z0-9]`` becomes one ``_``, stripped of ``_`` at
    the ends (``Bonterms_Mutual_NDA`` -> ``bonterms_mutual_nda``)."""
    raise not_implemented("pack_slug")


def classify_id(identifier: str) -> str:
    """``job`` | ``workspace`` | ``invalid``. Commands of one mode given the
    other kind raise ModeError naming the right command family."""
    raise not_implemented("classify_id")
