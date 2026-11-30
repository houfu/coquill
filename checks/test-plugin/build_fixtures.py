#!/usr/bin/env python3
"""Regenerate the vendor/ test folders and keep the script copies in step.

Run:  python3 -B build_fixtures.py     (standard library only; run it from this folder)
It writes the same small vendor/ folder into three places: the plugin root and each probe skill.
"""
import hashlib
import io
import os
import shutil
import stat
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "cq-ctest")
TARGETS = [
    os.path.join(PLUGIN, "vendor"),
    os.path.join(PLUGIN, "skills", "probe-a", "vendor"),
    os.path.join(PLUGIN, "skills", "probe-b", "vendor"),
]


def pyz_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in (
            ("minipkg/__init__.py", 'VERSION = "mini-1"\n'),
            ("minipkg/data.txt", "inside the archive\n"),
        ):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zf.writestr(info, data)
    return buf.getvalue()


def build(target):
    if os.path.isdir(target):
        shutil.rmtree(target)
    files = {
        "tinylib/__init__.py": b'VERSION = "tiny-1"\n\ndef hello():\n    return "tinylib works"\n',
        "nested/deeper/marker.txt": b"deep file survived\n",
        "data.bin": bytes((i * 7 + 3) % 256 for i in range(4096)),
        "run.sh": b"#!/bin/sh\necho run.sh ran\n",
        "mini.pyz": pyz_bytes(),
    }
    lines = []
    for rel, data in sorted(files.items()):
        path = os.path.join(target, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        if rel == "run.sh":
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        lines.append("%s  %s" % (hashlib.sha256(data).hexdigest(), rel))
    with open(os.path.join(target, "MANIFEST.sha256"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main():
    for t in TARGETS:
        build(t)
    src = os.path.join(PLUGIN, "skills", "probe-a", "scripts", "x.py")
    shutil.copyfile(src, os.path.join(PLUGIN, "skills", "probe-b", "scripts", "x.py"))
    eng = os.path.join(HERE, "..", "check7", "eng.py")
    shutil.copyfile(eng, os.path.join(PLUGIN, "skills", "calls", "scripts", "eng.py"))
    for n in ("in1.txt", "in2.txt"):
        shutil.copyfile(
            os.path.join(HERE, "..", "check7", "inbox", n),
            os.path.join(PLUGIN, "skills", "calls", "scripts", n),
        )
    print("fixtures rebuilt")


if __name__ == "__main__":
    main()
