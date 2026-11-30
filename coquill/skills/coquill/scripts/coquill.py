"""CoQuill entry point.

Run it with the Python that has lxml:

    python3 scripts/coquill.py <command> ...

The engine and its pure-Python dependencies live in coquill.pyz next to this
file. This script puts the archive on sys.path and calls coquill_engine.cli.main.

python-docx opens its default parts (templates/default.docx and the
default-*.xml files) through paths built from its own __file__. Inside a zip
those paths do not exist, so the python-docx package is unpacked once from the
archive into a private folder under the system temp directory (or
COQUILL_CACHE_DIR), named by the archive's sha256, and imported from there.
Everything else is imported straight from the archive.

This file is kept parseable by old interpreters so that the version check below
can print its message instead of a syntax error.
"""

import sys

MIN_PYTHON = (3, 11)


def python_too_old_message(version_info):
    """Return the message for an interpreter older than MIN_PYTHON, else None."""
    if tuple(version_info[:2]) >= MIN_PYTHON:
        return None
    return (
        "CoQuill needs Python %d.%d or later, but this is Python %d.%d (%s).\n"
        "Run it with a newer python3, for example: python3.11 %s\n"
        % (
            MIN_PYTHON[0],
            MIN_PYTHON[1],
            version_info[0],
            version_info[1],
            sys.executable or "unknown interpreter",
            " ".join(sys.argv) or "coquill.py",
        )
    )


import atexit  # noqa: E402  (after the version helper on purpose)
import hashlib  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402
import tempfile  # noqa: E402
import zipfile  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ARCHIVE = os.path.join(HERE, "coquill.pyz")
UNPACK_PREFIX = "docx/"
COMPLETE_MARKER = ".complete"


class BootstrapError(Exception):
    """The archive cannot be prepared; the message is meant for the user."""


def _archive_digest(archive):
    digest = hashlib.sha256()
    with open(archive, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def _members(archive, prefix):
    """Map each file under prefix in the archive to its size, refusing unsafe names."""
    members = {}
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            if ".." in name.split("/") or name.startswith("/"):
                raise BootstrapError("unsafe path in archive: %r" % name)
            members[name] = info.file_size
    return members


def _is_ours(path):
    """True if path is a real directory owned by us and not writable by others."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    if hasattr(os, "getuid"):
        if info.st_uid != os.getuid():
            return False
        if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return False
    return True


def _is_sound(path, members):
    """True if path is ours, complete, and still holds every member at full size.

    Temp cleaners delete files that have not been read for a while, and most of
    python-docx's default files are rarely read, so a folder can lose files
    while it is in use. A folder that fails this check is rebuilt.
    """
    if not _is_ours(path) or not os.path.isfile(os.path.join(path, COMPLETE_MARKER)):
        return False
    for name, size in members.items():
        try:
            if os.path.getsize(os.path.join(path, *name.split("/"))) != size:
                return False
        except OSError:
            return False
    return True


def _extract(archive, members, dest):
    with zipfile.ZipFile(archive) as zf:
        for name in sorted(members):
            target = os.path.join(dest, *name.split("/"))
            parent = os.path.dirname(target)
            if not os.path.isdir(parent):
                os.makedirs(parent)
            with zf.open(name) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    with open(os.path.join(dest, COMPLETE_MARKER), "w") as marker:
        marker.write(archive + "\n")


def unpack_docx(archive, cache_root=None):
    """Return a folder holding python-docx unpacked from archive.

    The folder is <cache_root>/coquill-<sha256[:16]>. It is written into a
    mkdtemp folder (mode 0700) and renamed into place, so a half-written folder
    is never used and two processes racing on first use both end up with a
    complete copy. A folder that has lost files is removed and rebuilt; one that
    is not ours is left alone and a private copy is used for this run instead.
    """
    if cache_root is None:
        cache_root = os.environ.get("COQUILL_CACHE_DIR") or tempfile.gettempdir()
    members = _members(archive, UNPACK_PREFIX)
    final = os.path.join(cache_root, "coquill-%s" % _archive_digest(archive)[:16])
    if _is_sound(final, members):
        return final
    if _is_ours(final):
        shutil.rmtree(final, ignore_errors=True)
    try:
        if not os.path.isdir(cache_root):
            os.makedirs(cache_root)
        staging = tempfile.mkdtemp(prefix=".coquill-unpack-", dir=cache_root)
    except OSError as exc:
        raise BootstrapError(
            "CoQuill needs a writable temporary folder to unpack python-docx's "
            "default files, and could not write to %s (%s). Set COQUILL_CACHE_DIR "
            "to a writable folder." % (cache_root, exc)
        )
    try:
        _extract(archive, members, staging)
        os.rename(staging, final)
        return final
    except OSError:
        if _is_sound(final, members):
            # Another process won the race.
            shutil.rmtree(staging, ignore_errors=True)
            return final
        if not _is_sound(staging, members):
            shutil.rmtree(staging, ignore_errors=True)
            raise BootstrapError(
                "could not unpack python-docx into %s; set COQUILL_CACHE_DIR to a "
                "writable folder." % cache_root
            )
        # `final` is not ours: use the private copy for this run only.
        atexit.register(shutil.rmtree, staging, True)
        return staging


def bootstrap(archive=ARCHIVE, cache_root=None):
    """Make the engine and its dependencies importable. Returns the docx folder."""
    if not os.path.isfile(archive):
        raise BootstrapError(
            "The engine archive is missing: %s\n"
            "A release ships it; in a source checkout, build it with "
            "`uv run python tools/build_pyz.py`." % archive
        )
    docx_dir = unpack_docx(archive, cache_root)
    for entry in (archive, docx_dir):
        while entry in sys.path:
            sys.path.remove(entry)
    # python-docx from the unpacked folder first, then everything else from the
    # archive (whose copy of docx/ is shadowed).
    sys.path[0:0] = [docx_dir, archive]
    return docx_dir


def main(argv=None):
    message = python_too_old_message(sys.version_info)
    if message:
        sys.stderr.write(message)
        return 2
    try:
        bootstrap()
    except BootstrapError as exc:
        sys.stderr.write("CoQuill: %s\n" % exc)
        return 2
    from coquill_engine.cli import main as engine_main

    return engine_main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
