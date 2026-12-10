"""``python -m coquill_engine`` entry point. Same as ``coquill.py``."""

from __future__ import annotations

import sys

from coquill_engine.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
