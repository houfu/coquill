#!/usr/bin/env python3
"""Check 4: can a script see and write the connected folder? Standard library only.

Usage (run from the folder's top, or pass --root):
  python3 folder_probe.py list              (a) list templates/ and count the files
  python3 folder_probe.py write             (b) write output/x/state.json
  python3 folder_probe.py tick              (c) add one numbered line to output/x/ticks.txt
  python3 folder_probe.py show              read back state.json and ticks.txt
  python3 folder_probe.py readall           (d) read every file in templates/ once, with timing
  python3 folder_probe.py slow [S] [I]      (c) keep running for S seconds (default 90), adding one
                                            line to output/x/slow.txt every I seconds (default 3), so
                                            the app can be closed while the script is still running

Every command prints one block between two marker lines.
If the folder is not there, that is a result, not an error: the block says so.
"""
import json
import os
import sys
import time

HOME = os.path.expanduser("~")


def red(text):
    text = str(text)
    return text.replace(HOME, "~") if HOME and HOME != "/" else text


def main():
    argv = sys.argv[1:]
    root = os.getcwd()
    if "--root" in argv:
        i = argv.index("--root")
        root = os.path.abspath(argv[i + 1])
        del argv[i : i + 2]
    cmd = argv[0] if argv else "list"
    rows = [("command", cmd), ("root", root), ("script", os.path.abspath(__file__))]
    templates = os.path.join(root, "templates")
    out = os.path.join(root, "output", "x")
    started = time.time()

    def row(k, v):
        rows.append((k, v))

    try:
        if cmd == "list":
            if not os.path.isdir(templates):
                row("templates_visible", "NO: no directory at %s" % templates)
                row("root_listing", sorted(os.listdir(root)) if os.path.isdir(root) else "root not a directory")
            else:
                found = []
                for r, _d, files in os.walk(templates):
                    for f in sorted(files):
                        p = os.path.join(r, f)
                        found.append((os.path.relpath(p, templates), os.path.getsize(p)))
                row("templates_visible", "YES")
                row("file_count", len(found))
                row("total_bytes", sum(s for _n, s in found))
                row("first_three", found[:3])
        elif cmd in ("write", "tick"):
            os.makedirs(out, exist_ok=True)
            if cmd == "write":
                path = os.path.join(out, "state.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"written_by": "folder_probe.py", "unix_time": int(time.time())}, fh)
            else:
                path = os.path.join(out, "ticks.txt")
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write("tick at unix_time %d\n" % int(time.time()))
            row("wrote", os.path.relpath(path, root))
            row("exists_after_write", os.path.isfile(path))
            row("size_bytes", os.path.getsize(path))
        elif cmd == "slow":
            total_s = float(argv[1]) if len(argv) > 1 else 90.0
            interval = float(argv[2]) if len(argv) > 2 else 3.0
            path = os.path.join(out, "slow.txt")
            ok = failed = 0
            first_error = None
            biggest_gap = 0.0
            last_ok = None
            n = 0
            row("started_utc", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(started)))
            while True:
                n += 1
                now = time.time()
                try:
                    os.makedirs(out, exist_ok=True)
                    with open(path, "a", encoding="utf-8") as fh:
                        fh.write("slow %03d at unix_time %d\n" % (n, int(now)))
                        fh.flush()
                        os.fsync(fh.fileno())
                    ok += 1
                    if last_ok is not None:
                        biggest_gap = max(biggest_gap, now - last_ok)
                    last_ok = now
                except Exception as exc:  # noqa: BLE001 - a failed write is a result here
                    failed += 1
                    if first_error is None:
                        first_error = "line %d: %s: %s" % (n, type(exc).__name__, exc)
                if now - started >= total_s:
                    break
                time.sleep(interval)
            row("lines_attempted", n)
            row("lines_written_ok", ok)
            row("lines_failed", failed)
            row("first_error", first_error or "none")
            row("biggest_gap_between_good_writes_s", "%.1f" % biggest_gap)
            row("finished_utc", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()))
        elif cmd == "show":
            for name in ("state.json", "ticks.txt", "slow.txt"):
                p = os.path.join(out, name)
                if os.path.isfile(p) and name == "slow.txt":
                    lines = open(p, encoding="utf-8").read().splitlines()
                    times = [int(x.rsplit(" ", 1)[1]) for x in lines if x.rsplit(" ", 1)[-1].isdigit()]
                    gaps = [b - a for a, b in zip(times, times[1:])]
                    row(name, "%d lines; first: %s; last: %s; biggest gap between lines: %ss"
                        % (len(lines), lines[0] if lines else "-", lines[-1] if lines else "-",
                           max(gaps) if gaps else "-"))
                elif os.path.isfile(p):
                    row(name, open(p, encoding="utf-8").read().strip().replace("\n", " | "))
                else:
                    row(name, "NOT FOUND at output/x/%s" % name)
        elif cmd == "readall":
            n = total = 0
            for r, _d, files in os.walk(templates):
                for f in files:
                    with open(os.path.join(r, f), "rb") as fh:
                        total += len(fh.read())
                    n += 1
            row("files_read", n)
            row("bytes_read", total)
        else:
            row("error", "unknown command")
    except Exception as exc:  # noqa: BLE001 - a failure is a result here
        row("ERROR", "%s: %s" % (type(exc).__name__, exc))
    row("seconds", "%.2f" % (time.time() - started))

    print("===== CQ-FOLDER BEGIN =====")
    for k, v in rows:
        print("%s: %s" % (k, red(v)))
    print("===== CQ-FOLDER END =====")


if __name__ == "__main__":
    main()
