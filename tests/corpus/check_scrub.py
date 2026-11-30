"""Scrub check for tests/corpus.

Scans every file under tests/corpus (this script excluded), including every part of every
.docx/.docm/.dotx archive (document.xml, headers, footers, footnotes, docProps/core.xml,
app.xml, custom.xml, ...), for:

  * absolute local paths: /Users/, /private/tmp, scratchpad
  * the machine user name "houfu"
  * email addresses (addresses under the reserved ".example" TLD, RFC 2606, are the
    fictitious parties of the test documents and are reported separately, not as findings)

Usage:  python3 tests/corpus/check_scrub.py        (from the repo root or anywhere)
Exit code 0: no finding outside KNOWN_UNDECIDED.  1: a new finding.  Findings listed in
KNOWN_UNDECIDED are metadata/output probes whose content is the point; they are printed
every run so the decision is not forgotten.
"""

import pathlib
import re
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
SELF = pathlib.Path(__file__).resolve()

PATTERNS = {
    "local-path": re.compile(rb"/Users/|/private/tmp|scratchpad", re.I),
    "user-name": re.compile(rb"houfu", re.I),
    "email": re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
}
# Generic placeholders already public in this repository's history.
ALLOWED_EMAILS = {"user@company.com"}
ARCHIVE_EXT = {".docx", ".docm", ".dotx", ".zip"}

# (relative path, member) pairs kept byte-identical despite a hit. Empty: the two
# code-execution render outputs that carried a local path were left out of the corpus.
KNOWN_UNDECIDED = set()


def scan_bytes(data):
    """Yield (kind, matched text) for each hit; .example emails are skipped."""
    for kind, pat in PATTERNS.items():
        for m in pat.finditer(data):
            text = m.group(0).decode("latin-1")
            if kind == "email" and (
                text.lower().endswith(".example") or text.lower() in ALLOWED_EMAILS
            ):
                continue
            yield kind, text


def main():
    findings, known, example_mail, scanned, parts = [], [], 0, 0, 0
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path == SELF or path.name == ".DS_Store" or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(ROOT).as_posix()
        scanned += 1
        if path.suffix.lower() in ARCHIVE_EXT and zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    parts += 1
                    data = z.read(name)
                    example_mail += len(re.findall(rb"@[A-Za-z0-9.-]+\.example", data))
                    for kind, text in scan_bytes(data):
                        row = (rel, name, kind, text)
                        (known if (rel, name) in KNOWN_UNDECIDED else findings).append(row)
        else:
            data = path.read_bytes()
            example_mail += len(re.findall(rb"@[A-Za-z0-9.-]+\.example", data))
            for kind, text in scan_bytes(data):
                findings.append((rel, "-", kind, text))
    print(f"scanned {scanned} files, {parts} archive parts")
    print(f"fictitious .example e-mail addresses (allowed): {example_mail}")
    print(f"KNOWN, undecided (docx kept byte-identical): {len(known)} hits")
    for rel, name, kind, text in sorted(set(known)):
        print(f"  KNOWN {rel} :: {name} [{kind}] {text}")
    print(f"NEW findings: {len(findings)}")
    for rel, name, kind, text in sorted(set(findings)):
        print(f"  FINDING {rel} :: {name} [{kind}] {text}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
