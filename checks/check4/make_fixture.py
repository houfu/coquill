#!/usr/bin/env python3
"""Check 4: build the test folder you will connect to a cloud session. Standard library only.

Run on YOUR machine:   python3 make_fixture.py <where-to-make-it>
Example:               python3 make_fixture.py ~/Desktop/cq-check4

It makes:
  <folder>/templates/pack20/    20 Word-style files (real zip containers, 4 KB to about 400 KB)
  <folder>/output/              empty
  <folder>/folder_probe.py      the script the session will run
Open none of the files in the template folder before the test. That is the point.
"""
import os
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def make_docx_like(path, size_kb, n):
    """A zip with a Word-like layout. It need not open in Word; it only needs real sizes."""
    filler = bytes((i * 31 + n) % 251 for i in range(1024))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document>file %02d</w:document>" % n)
        zf.writestr("word/media/pad.bin", filler * size_kb)


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = os.path.abspath(os.path.expanduser(sys.argv[1]))
    if os.path.exists(root) and os.listdir(root):
        print("Folder already exists and is not empty: %s. Choose a new name." % root)
        return 1
    pack = os.path.join(root, "templates", "pack20")
    os.makedirs(pack)
    os.makedirs(os.path.join(root, "output"))
    sizes = [4, 8, 12, 20, 30, 45, 60, 80, 100, 120, 150, 180, 200, 230, 260, 300, 330, 360, 390, 400]
    for n, kb in enumerate(sizes, start=1):
        make_docx_like(os.path.join(pack, "file%02d.docx" % n), kb, n)
    shutil.copyfile(os.path.join(HERE, "folder_probe.py"), os.path.join(root, "folder_probe.py"))
    print("Made %s with %d template files." % (root, len(sizes)))
    print("Connect that folder to the session. Do not open any file in templates/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
