"""Root test configuration: import the engine and the vendored dependencies.

engine/ comes first, then vendor/, ahead of everything else on sys.path, so
tests exercise the vendored copies of Jinja2, PyYAML, docxtpl and python-docx
(which are deliberately not installed in the dev venv). lxml comes from the venv.
Fixtures belong in conftest.py files in the test subdirectories.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

for entry in reversed([REPO / "engine", REPO / "vendor"]):
    path = str(entry)
    if path in sys.path:
        sys.path.remove(path)
    sys.path.insert(0, path)
