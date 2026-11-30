#!/usr/bin/env python3
"""CoQuill v4 design check helper (checks 3, 6, 14). Standard library only.

Usage:  python3 x.py <label> [--template PATH]

Prints ONE block between two marker lines. Copy the whole block back.
Paths under your home folder are shown as "~". Nothing is installed or sent anywhere.
It writes one tiny test file next to the skill and deletes it again.
"""
import hashlib
import importlib
import os
import platform
import re
import sys
import zipfile

HOME = os.path.expanduser("~")
OUT = []


def red(value):
    text = str(value)
    if HOME and HOME not in ("/", ""):
        text = text.replace(HOME, "~")
    return text


def put(key, value):
    OUT.append((key, red(value)))


def item(key, fn):
    """Run fn; never let one failing probe stop the others."""
    try:
        put(key, fn())
    except Exception as exc:  # noqa: BLE001 - we want every failure reported
        put(key, "ERROR %s: %s" % (type(exc).__name__, exc))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def listing(path, limit=40):
    if not os.path.isdir(path):
        return "NOT FOUND (%s)" % path
    names = []
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            names.append(os.path.relpath(os.path.join(root, name), path))
    shown = ", ".join(names[:limit])
    more = "" if len(names) <= limit else " ... (+%d more)" % (len(names) - limit)
    return "%d files: %s%s" % (len(names), shown, more)


def vendor_report(vendor):
    """Compare every file in a vendor folder with its MANIFEST.sha256."""
    if not os.path.isdir(vendor):
        return "NOT FOUND (%s)" % vendor
    manifest = os.path.join(vendor, "MANIFEST.sha256")
    if not os.path.isfile(manifest):
        return "folder found, but MANIFEST.sha256 is missing"
    want = {}
    with open(manifest, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                digest, rel = line.split("  ", 1)
                want[rel] = digest
    ok = missing = bad = 0
    for rel, digest in want.items():
        path = os.path.join(vendor, rel)
        if not os.path.isfile(path):
            missing += 1
        elif sha256(path) == digest:
            ok += 1
        else:
            bad += 1
    extra = []
    for root, _dirs, files in os.walk(vendor):
        for name in files:
            rel = os.path.relpath(os.path.join(root, name), vendor)
            if rel != "MANIFEST.sha256" and rel not in want:
                extra.append(rel)
    run_sh = os.path.join(vendor, "run.sh")
    exec_bit = os.access(run_sh, os.X_OK) if os.path.isfile(run_sh) else "no run.sh"
    return "expected=%d intact=%d missing=%d changed=%d extra=%d exec_bit_kept=%s" % (
        len(want),
        ok,
        missing,
        bad,
        len(extra),
        exec_bit,
    )


def import_from(path, module, attr):
    """Import a module from a folder or a .pyz archive, then forget it."""
    if not os.path.exists(path):
        return "NOT FOUND (%s)" % path
    sys.path.insert(0, path)
    try:
        mod = importlib.import_module(module)
        return "imported %s, %s=%s" % (module, attr, getattr(mod, attr))
    finally:
        sys.path.remove(path)
        sys.modules.pop(module, None)


def write_test(folder):
    if not os.path.isdir(folder):
        return "NOT FOUND (%s)" % folder
    path = os.path.join(folder, ".cq_write_test")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        return "can write here"
    except OSError as exc:
        return "cannot write here (%s)" % exc
    finally:
        if os.path.exists(path):
            os.remove(path)


def main():
    argv = sys.argv[1:]
    label = argv[0] if argv and not argv[0].startswith("--") else "unlabelled"
    template = None
    if "--template" in argv:
        i = argv.index("--template")
        template = argv[i + 1] if i + 1 < len(argv) else ""

    here = os.path.dirname(os.path.abspath(__file__))
    skill_dir = os.path.dirname(here)
    skills_dir = os.path.dirname(skill_dir)
    plugin_root = os.path.dirname(skills_dir)

    put("label", label)
    put("args", argv)
    put("script_as_run (__file__)", __file__)
    put("script_real_path", os.path.realpath(__file__))
    item("python", lambda: "%s on %s" % (platform.python_version(), platform.platform()))
    item("cwd", os.getcwd)
    item(
        "env CLAUDE_SKILL_DIR / CLAUDE_PLUGIN_ROOT",
        lambda: "%s / %s"
        % (os.environ.get("CLAUDE_SKILL_DIR", "(not set)"), os.environ.get("CLAUDE_PLUGIN_ROOT", "(not set)")),
    )
    item(
        "path_contains_version_like_1.2.3",
        lambda: "yes" if re.search(r"\d+\.\d+\.\d+", os.path.realpath(__file__)) else "no",
    )

    # Check 3: does vendor/ survive installation?
    item("skill_folder_contents", lambda: listing(skill_dir))
    item("own_vendor (skill/vendor)", lambda: vendor_report(os.path.join(skill_dir, "vendor")))
    item(
        "own_vendor_import_folder",
        lambda: import_from(os.path.join(skill_dir, "vendor"), "tinylib", "VERSION"),
    )
    item(
        "own_vendor_import_from_pyz",
        lambda: import_from(os.path.join(skill_dir, "vendor", "mini.pyz"), "minipkg", "VERSION"),
    )

    # Check 14: can this skill reach what sits above and beside it?
    item("skills_visible_beside_this_one", lambda: ", ".join(sorted(os.listdir(skills_dir))))
    item("plugin_root_guess", lambda: plugin_root)
    item(
        "plugin_json_at_root",
        lambda: open(os.path.join(plugin_root, ".claude-plugin", "plugin.json"), encoding="utf-8")
        .read()
        .replace("\n", " ")
        if os.path.isfile(os.path.join(plugin_root, ".claude-plugin", "plugin.json"))
        else "NOT FOUND",
    )
    item("shared_root_vendor (plugin/vendor)", lambda: vendor_report(os.path.join(plugin_root, "vendor")))
    item(
        "shared_note",
        lambda: open(os.path.join(plugin_root, "shared", "note.txt"), encoding="utf-8").read().strip()
        if os.path.isfile(os.path.join(plugin_root, "shared", "note.txt"))
        else "NOT FOUND (plugin_root/shared/note.txt)",
    )
    for sib in ("probe-a", "probe-b"):
        item(
            "sibling_%s_script_present" % sib,
            lambda sib=sib: "yes" if os.path.isfile(os.path.join(skills_dir, sib, "scripts", "x.py")) else "no",
        )
    item("write_test_skill_folder", lambda: write_test(skill_dir))
    item("write_test_plugin_root", lambda: write_test(plugin_root))

    # Check 6: a template path handed over from another plugin
    if template is not None:

        def tpl():
            if not template:
                return "--template given with no path"
            if not os.path.isfile(template):
                return "NOT FOUND or not a file: %s" % template
            with open(template, encoding="utf-8", errors="replace") as fh:
                first = fh.readline().strip()
            return "FOUND size=%d sha256=%s first_line=%r" % (os.path.getsize(template), sha256(template), first[:80])

        item("template_path_given", lambda: template)
        item("template_check", tpl)

    block = ["===== CQ-CHECK RESULT BEGIN ====="]
    block += ["%s: %s" % (k, v) for k, v in OUT]
    block.append("===== CQ-CHECK RESULT END =====")
    print("\n".join(block))


if __name__ == "__main__":
    main()
