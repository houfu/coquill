#!/usr/bin/env python3
"""Stand-in for the CoQuill engine, for check 7 (permission prompts). Standard library only.

It does no real work. It only has the same SHAPE as the real engine's calls, so you can
count how many permission prompts each form of call causes.

  python3 eng.py start  <job>
  python3 eng.py set    <job>                  (values arrive on standard input)
  python3 eng.py set    <job> --in <file>      (values come from a file)
  python3 eng.py set    <job> --json '<object>'  (values come in one line)
  python3 eng.py status <job>

Input lines look like   key: value   and the last line must be   !end
It keeps its notes in ./cq-jobs/<job>/state.json (relative to where it is run).
Paths under your home folder are shown as "~".
"""
import json
import os
import sys

HOME = os.path.expanduser("~")


def red(text):
    text = str(text)
    return text.replace(HOME, "~") if HOME and HOME != "/" else text


def state_path(job):
    root = os.environ.get("CQ_JOBS", "cq-jobs")
    return os.path.join(root, job, "state.json")


def load(job):
    path = state_path(job)
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return {"job": job, "values": {}, "calls": 0}


def save(job, state):
    path = state_path(job)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def parse_lines(text):
    """key: value lines; lines starting with spaces continue the last value."""
    values, key, seen_end = {}, None, False
    for line in text.splitlines():
        if line == "!end":
            seen_end = True
            break
        if line.startswith(" ") and key:
            values[key] += "\n" + line.strip()
        elif ": " in line:
            key, val = line.split(": ", 1)
            values[key.strip()] = val
        elif line.strip():
            values.setdefault("_unparsed", "")
            values["_unparsed"] += line + "\n"
    return values, seen_end


def main():
    argv = sys.argv[1:]
    report = {
        "script (__file__)": __file__,
        "argv": argv,
        "cwd": os.getcwd(),
    }
    if len(argv) < 2:
        print("usage: eng.py start|set|status <job> [--in FILE | --json OBJECT]")
        return 2
    cmd, job = argv[0], argv[1]
    state = load(job)
    form = "none"
    stdin_bytes = None

    if cmd == "start":
        form = "single line"
        save(job, state)
    elif cmd == "status":
        form = "single line"
    elif cmd == "set":
        if "--in" in argv:
            form = "--in file"
            path = argv[argv.index("--in") + 1]
            with open(path, "rb") as fh:
                raw = fh.read()
            text, seen_end = raw.decode("utf-8"), None
            values, seen_end = parse_lines(text)
        elif "--json" in argv:
            form = "--json one line"
            values, seen_end = json.loads(argv[argv.index("--json") + 1]), True
        else:
            form = "standard input (here-document)"
            raw = sys.stdin.buffer.read()
            stdin_bytes = len(raw)
            values, seen_end = parse_lines(raw.decode("utf-8"))
        state["values"].update(values)
        state["calls"] += 1
        save(job, state)
        report["keys_received"] = sorted(values)
        report["terminator_seen"] = seen_end
        report["non_ascii_value_intact"] = "Müller 東京" in json.dumps(values, ensure_ascii=False)
        report["ampersand_value_intact"] = "Baker & Finch" in json.dumps(values, ensure_ascii=False)
        report["bare_END_line_intact"] = any("\nEND" in v or v.startswith("END") for v in values.values()) or None
    elif cmd != "status":
        print("unknown command: %s" % cmd)
        return 2

    report["form_used"] = form
    report["stdin_bytes"] = stdin_bytes
    report["job"] = job
    report["set_calls_so_far"] = state["calls"]
    report["keys_in_state"] = sorted(state["values"])
    print("===== CQ-ENG RESULT BEGIN =====")
    for k, v in report.items():
        print("%s: %s" % (k, red(v)))
    print("===== CQ-ENG RESULT END =====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
