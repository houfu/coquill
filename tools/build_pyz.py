"""Pack the engine and its vendored dependencies into the skill's coquill.pyz.

    uv run python tools/build_pyz.py
    uv run python tools/build_pyz.py --engine engine --vendor vendor --out DIR

Writes, into the output directory (default coquill/skills/coquill/scripts/):

    coquill.pyz                        engine/coquill_engine/ plus every package
                                       in vendor/ (not vendor/LICENSES/)
    LICENSES/THIRD_PARTY_LICENSES.txt  every vendored licence in one file, so
                                       the skill stays within 20 companion files

The archive is deterministic: entries sorted by name, a fixed timestamp, fixed
permissions, no compression (so the bytes do not depend on the zlib build).
Two builds from the same tree have the same sha256. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_ENGINE = REPO / "engine"
DEFAULT_VENDOR = REPO / "vendor"
DEFAULT_OUT = REPO / "coquill" / "skills" / "coquill" / "scripts"
#: Every file of the engine package, one per line (PKG-5): the build refuses to
#: pack an engine that lacks one, or has one the manifest does not list.
DEFAULT_MANIFEST = Path(__file__).resolve().parent / "engine_manifest.txt"

ARCHIVE_NAME = "coquill.pyz"
LICENCE_DIR = "LICENSES"
LICENCE_FILE = "THIRD_PARTY_LICENSES.txt"
ENGINE_PACKAGE = "coquill_engine"
# vendor/ entries that are bookkeeping, not importable code.
VENDOR_SKIP = {"LICENSES", "VERSIONS.toml"}
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o100644 << 16  # regular file, rw-r--r--


def wanted(path: Path) -> bool:
    """Leave out caches, compiled files and dot-files."""
    if any(part == "__pycache__" or part.startswith(".") for part in path.parts):
        return False
    return path.suffix not in {".pyc", ".pyo"}


def collect(engine: Path, vendor: Path) -> dict[str, Path]:
    """Map archive names to source files."""
    package = engine / ENGINE_PACKAGE
    if not (package / "__init__.py").is_file():
        raise SystemExit(f"engine package not found: {package}/__init__.py")
    entries: dict[str, Path] = {}

    def add(root: Path, source: Path) -> None:
        name = source.relative_to(root).as_posix()
        if name in entries:
            raise SystemExit(f"duplicate archive entry {name!r} from {source}")
        entries[name] = source

    for source in package.rglob("*"):
        if source.is_file() and wanted(source.relative_to(engine)):
            add(engine, source)
    for top in sorted(vendor.iterdir()):
        if top.name in VENDOR_SKIP or not wanted(Path(top.name)):
            continue
        if top.is_file():
            add(vendor, top)
            continue
        for source in top.rglob("*"):
            if source.is_file() and wanted(source.relative_to(vendor)):
                add(vendor, source)
    return entries


def engine_files(engine: Path) -> list[str]:
    """The engine package's files, as archive names, sorted."""
    package = engine / ENGINE_PACKAGE
    return sorted(
        p.relative_to(engine).as_posix()
        for p in package.rglob("*")
        if p.is_file() and wanted(p.relative_to(engine))
    )


def read_manifest(manifest: Path) -> list[str]:
    lines = manifest.read_text(encoding="utf-8").splitlines()
    return sorted(ln.strip() for ln in lines if ln.strip() and not ln.startswith("#"))


def check_manifest(engine: Path, manifest: Path) -> None:
    """SystemExit naming every missing or unlisted engine file."""
    expected, found = set(read_manifest(manifest)), set(engine_files(engine))
    problems = [f"missing engine file: {n}" for n in sorted(expected - found)]
    problems += [
        f"engine file not in the manifest: {n}" for n in sorted(found - expected)
    ]
    if problems:
        raise SystemExit(
            "\n".join(problems)
            + f"\n(manifest: {manifest}; after adding or removing a module on purpose, "
            "run `uv run python tools/build_pyz.py --write-manifest`)"
        )


def write_manifest(engine: Path, manifest: Path) -> None:
    header = (
        "# Every file of engine/coquill_engine/, checked by tools/build_pyz.py.\n"
        "# Regenerate after adding or removing a module on purpose:\n"
        "#     uv run python tools/build_pyz.py --write-manifest\n"
    )
    manifest.write_text(header + "\n".join(engine_files(engine)) + "\n", "utf-8")


def write_archive(entries: dict[str, Path], target: Path) -> None:
    """Write a deterministic zip to target, atomically."""
    fd, tmp = tempfile.mkstemp(prefix=".coquill-", suffix=".pyz", dir=target.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
            for name in sorted(entries):
                info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
                info.create_system = (
                    3  # Unix, so external_attr means the same everywhere
                )
                info.external_attr = FILE_MODE
                info.compress_type = zipfile.ZIP_STORED
                zf.writestr(info, entries[name].read_bytes())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def licence_text(vendor: Path) -> str:
    spec = tomllib.loads((vendor / "VERSIONS.toml").read_text(encoding="utf-8"))
    packages = spec["package"]
    lines = [
        "Third-party software bundled in coquill.pyz",
        "=" * 43,
        "",
        "coquill.pyz contains the CoQuill engine and the following packages,",
        "each under its own licence, reproduced in full below. docxtpl is",
        "included unmodified under the GNU LGPL 2.1; its source is the .py files",
        "inside coquill.pyz, which can be replaced with any compatible version.",
        "lxml is not bundled; it comes from the Python environment.",
        "",
    ]
    for pkg in packages:
        trim = ", ".join(pkg.get("trim", [])) or "none"
        lines.append(
            f"  {pkg['name']} {pkg['version']}  ({pkg['licence']})  trimmed: {trim}"
        )
    lines.append("")
    body = "\n".join(lines) + "\n"
    for pkg in packages:
        path = vendor / "LICENSES" / f"{pkg['name']}.txt"
        text = path.read_text(encoding="utf-8").rstrip("\n")
        body += "\n" + "#" * 78 + "\n" + text + "\n"
    return body


def build(
    engine: Path = DEFAULT_ENGINE,
    vendor: Path = DEFAULT_VENDOR,
    out: Path = DEFAULT_OUT,
    manifest: Path | None = DEFAULT_MANIFEST,
) -> Path:
    """Build the archive and licence file into out; return the archive path.
    With a manifest (the default), refuse an engine that does not match it."""
    if manifest is not None:
        check_manifest(engine, manifest)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / ARCHIVE_NAME
    write_archive(collect(engine, vendor), archive)
    licences = out / LICENCE_DIR
    licences.mkdir(exist_ok=True)
    for stale in licences.iterdir():
        if stale.name != LICENCE_FILE and stale.is_file():
            stale.unlink()
    (licences / LICENCE_FILE).write_text(licence_text(vendor), encoding="utf-8")
    return archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", type=Path, default=DEFAULT_ENGINE)
    parser.add_argument("--vendor", type=Path, default=DEFAULT_VENDOR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--write-manifest",
        action="store_true",
        help="record the engine's current files as the expected set, then build",
    )
    args = parser.parse_args(argv)
    if args.write_manifest:
        write_manifest(args.engine, args.manifest)
    archive = build(args.engine, args.vendor, args.out, args.manifest)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(f"{archive}  {archive.stat().st_size} bytes  sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
