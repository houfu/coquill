"""CoQuill v4 engine.

The contract for every module in this package is ``engine/DESIGN.md``. The
shapes it describes live in :mod:`coquill_engine.schema`; when the two disagree,
the code in ``schema/`` is the source of truth and ``DESIGN.md`` is fixed.

Import rule for the whole package: importing any module must succeed with the
standard library alone. Vendored Jinja2 / PyYAML / MarkupSafe are imported inside
functions or in modules that are only reached through such functions; lxml,
python-docx and docxtpl are imported only inside :mod:`coquill_engine.word`
(see DESIGN.md §2.2), and only inside functions.
"""

from __future__ import annotations

ENGINE_VERSION = "4.0.0.dev0"

#: Schema identifiers written into every persisted file. Bump on breaking change.
COMPILED_SCHEMA = "coquill.compiled/6"
OVERLAY_SCHEMA_VERSION = 3
JOB_SCHEMA = "coquill.job/1"
WORKSPACE_SCHEMA = "coquill.workspace/1"
RESPONSE_SCHEMA = "coquill.response/1"

__all__ = [
    "ENGINE_VERSION",
    "COMPILED_SCHEMA",
    "OVERLAY_SCHEMA_VERSION",
    "JOB_SCHEMA",
    "WORKSPACE_SCHEMA",
    "RESPONSE_SCHEMA",
]
