"""Render each docx probe with a context built ONLY from the analyzer's manifest
(what the interview would collect), then report rendered text and validation."""
import sys, os, json, glob, subprocess, yaml
from docx import Document
fill = {"boolean": True, "number": "100", "date": "2026-12-01"}
for d in sorted(glob.glob("dprobes/d[2346]_*")):
    m = yaml.safe_load(open(f"{d}/manifest.yaml"))
    ctx = {}
    for v in m["variables"]:
        ctx[v["name"]] = fill.get(v["type"], "VAL_" + v["name"].replace(".", "_"))
    for c in m["conditionals"]:
        for v in c["if_variables"] + c["else_variables"]:
            ctx[v["name"]] = "VAL_" + v["name"]
    for l in m["loops"]:
        ctx[l["collection"]] = [{v["name"]: "ITEM_" + v["name"] for v in l["variables"]}]
    cf = f"ctx/mctx_{os.path.basename(d)}.json"; json.dump(ctx, open(cf, "w"))
    tpl = glob.glob(f"{d}/*.docx")[0]
    r = subprocess.run(["./py.sh", "repo/scripts/render.py", "--template", tpl, "--format", "docx", "--context", cf, "--output-dir", "out", "--job-name", "m_" + os.path.basename(d)], capture_output=True, text=True)
    try:
        j = json.loads(r.stdout); out = Document(j["files"][0])
        print(d, "| ctx keys", list(ctx), "| validation", j["validation"]["passed"])
        print("   body", [p.text for p in out.paragraphs], "tables", [[c.text for row in t.rows for c in row.cells] for t in out.tables])
    except Exception:
        print(d, "RENDER FAILED", r.stderr[-300:])
