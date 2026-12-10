"""Reproduce vendor/ from vendor/VERSIONS.toml.

    uv run python tools/vendor.py            # download (cached), verify, rewrite vendor/
    uv run python tools/vendor.py --check    # rebuild into a temp dir and diff with vendor/

Every source archive and every licence fetched from a URL is checked against the
sha256 recorded in VERSIONS.toml before anything is extracted. Members are read
in memory and written only after their paths are validated, so a hostile archive
cannot write outside vendor/. Standard library only.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import http.client
import io
import os
import shutil
import ssl
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parent.parent
VENDOR = REPO / "vendor"
VERSIONS = VENDOR / "VERSIONS.toml"
CACHE = REPO / "build" / "vendor-cache"
KEEP = {"VERSIONS.toml"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ssl_context() -> ssl.SSLContext:
    """Default context, falling back to the OS bundle when Python has no CA file.

    python.org builds on macOS ship without CA certificates until their
    "Install Certificates" step is run. Integrity does not rest on TLS here (every
    download is checked by sha256), but verification stays on.
    """
    context = ssl.create_default_context()
    if not context.get_ca_certs() and os.path.isfile("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def download(url: str, attempts: int = 5) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(
                url, timeout=60, context=ssl_context()
            ) as response:
                # Read in chunks: a single read() of the whole body has been seen
                # to end short behind an HTTP proxy.
                chunks = []
                while chunk := response.read(64 * 1024):
                    chunks.append(chunk)
                data = b"".join(chunks)
                length = response.headers.get("Content-Length")
                if length is not None and int(length) != len(data):
                    raise http.client.IncompleteRead(data, int(length) - len(data))
                return data
        except (OSError, http.client.HTTPException) as exc:
            if attempt == attempts:
                raise SystemExit(f"download failed: {url}: {exc}") from exc
    raise AssertionError("unreachable")


def fetch(url: str, expected: str, cache_name: str, offline: bool) -> bytes:
    """Return the bytes at url, from the cache when present, verified by sha256."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / cache_name
    if cached.is_file() and sha256(cached.read_bytes()) == expected:
        return cached.read_bytes()
    if offline:
        raise SystemExit(f"{cache_name}: not in {CACHE} and --offline was given")
    data = download(url)
    actual = sha256(data)
    if actual != expected:
        raise SystemExit(
            f"{cache_name}: sha256 mismatch\n  expected {expected}\n  got      {actual}"
        )
    cached.write_bytes(data)
    return data


def members(source: str, data: bytes):
    """Yield (archive path, bytes) for every regular file in a wheel or sdist."""
    if source.endswith(".whl") or source.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if not info.is_dir():
                    yield info.filename, zf.read(info)
    elif source.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for info in tf.getmembers():
                if info.isfile():
                    yield info.name, tf.extractfile(info).read()
    else:
        raise SystemExit(f"{source}: unsupported archive type")


def safe_relpath(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise SystemExit(f"refusing unsafe archive path: {name!r}")
    return path


def selected(rel: str, include: list[str], trim: list[str]) -> bool:
    if "__pycache__" in rel.split("/") or rel.endswith((".pyc", ".pyo")):
        return False
    if not any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in include):
        return False
    return not any(rel == t or (t.endswith("/") and rel.startswith(t)) for t in trim)


def licence_filename(name: str) -> str:
    return f"{name}.txt"


def populate(target: Path, offline: bool) -> None:
    """Write every vendored package and licence into target (an existing dir)."""
    spec = tomllib.loads(VERSIONS.read_text(encoding="utf-8"))
    licences = target / "LICENSES"
    licences.mkdir(parents=True, exist_ok=True)
    for pkg in spec["package"]:
        name, source = pkg["name"], pkg["source"]
        data = fetch(pkg["url"], pkg["sha256"], source, offline)
        strip = pkg.get("strip", "")
        include, trim = pkg["include"], pkg.get("trim", [])
        licence_text = None
        written = 0
        for arcname, content in members(source, data):
            if arcname == pkg.get("licence_file"):
                licence_text = content
            if not arcname.startswith(strip):
                continue
            rel = arcname[len(strip) :]
            if not selected(rel, include, trim):
                continue
            out = target.joinpath(*safe_relpath(rel).parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(content)
            written += 1
        if written == 0:
            raise SystemExit(f"{name}: no files matched include={include}")
        if "licence_url" in pkg:
            licence_text = fetch(
                pkg["licence_url"],
                pkg["licence_sha256"],
                f"{name}-{pkg['version']}-LICENCE.txt",
                offline,
            )
        if licence_text is None:
            raise SystemExit(f"{name}: licence file not found in {source}")
        header = (
            f"{name} {pkg['version']} ({pkg['licence']})\n"
            f"Source: {source} (sha256 {pkg['sha256']})\n"
            f"{'=' * 78}\n\n"
        ).encode()
        (licences / licence_filename(name)).write_bytes(header + licence_text)
        print(f"{name} {pkg['version']}: {written} files")


def tree(root: Path) -> set[str]:
    return {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.name not in KEEP
    }


def check(offline: bool) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp)
        populate(fresh, offline)
        want, have = tree(fresh), tree(VENDOR)
        problems = [f"missing: {p}" for p in sorted(want - have)]
        problems += [f"unexpected: {p}" for p in sorted(have - want)]
        for rel in sorted(want & have):
            if not filecmp.cmp(fresh / rel, VENDOR / rel, shallow=False):
                problems.append(f"differs: {rel}")
    for line in problems:
        print(line)
    print("vendor/ matches VERSIONS.toml" if not problems else "vendor/ is stale")
    return 1 if problems else 0


def rewrite(offline: bool) -> None:
    """Populate a staging folder first, so a failed download leaves vendor/ intact."""
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vendor-", dir=CACHE.parent) as tmp:
        staging = Path(tmp)
        populate(staging, offline)
        for child in VENDOR.iterdir():
            if child.name in KEEP:
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        for child in staging.iterdir():
            child.rename(VENDOR / child.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="diff, do not write")
    parser.add_argument("--offline", action="store_true", help="use the cache only")
    args = parser.parse_args(argv)
    if args.check:
        return check(args.offline)
    rewrite(args.offline)
    return 0


if __name__ == "__main__":
    sys.exit(main())
