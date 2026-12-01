"""Search WhatsApp's loaded JavaScript, for when a module or function the scripts call has changed.

    python -X utf8 grep_src.py NEEDLE [CONTEXT_CHARS] [--out FILE]
    python -X utf8 grep_src.py --module WAWebMediaPrepSendToChat [--out FILE]

NEEDLE prints the code around each hit. Minified function names don't survive a build, so search
for module names and string literals: `__d("WAWebPrepRawMedia"` finds where a module is defined.
--module prints that module's whole definition (WhatsApp's bundles hold one module per line), which
is what you need to read a function's real signature. Module sources run to tens of KB: use --out.
To see what a module exports at runtime instead, run modules.js through cdp.py.
"""
import argparse
import json
import os
import sys

import websocket

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp import page_ws  # noqa: E402

p = argparse.ArgumentParser(description="Search WhatsApp's loaded JavaScript.")
p.add_argument("needle", nargs="?", help="text to find")
p.add_argument("context", nargs="?", type=int, default=400, help="characters shown around each hit")
p.add_argument("--module", help="print the whole definition of this module")
p.add_argument("--out", help="write the result here instead of printing it")
a = p.parse_args()
if not a.needle and not a.module:
    p.error("give a NEEDLE or --module NAME")
needle = f'__d("{a.module}",' if a.module else a.needle

ws = websocket.create_connection(page_ws(), timeout=60, suppress_origin=True)
nid = [0]
found = []


def call(method, params=None):
    nid[0] += 1
    my = nid[0]
    ws.send(json.dumps({"id": my, "method": method, "params": params or {}}))
    events = []
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == my:
            return m, events
        events.append(m)


_, ev = call("Debugger.enable")
scripts = [e["params"] for e in ev if e.get("method") == "Debugger.scriptParsed"]
ws.settimeout(2)
try:  # collect the remaining scriptParsed events
    while True:
        m = json.loads(ws.recv())
        if m.get("method") == "Debugger.scriptParsed":
            scripts.append(m["params"])
except Exception:
    pass
ws.settimeout(60)
print("scripts:", len(scripts), file=sys.stderr)
for s in scripts:
    if not s.get("url"):
        continue
    r, _ = call("Debugger.searchInContent", {"scriptId": s["scriptId"], "query": needle})
    hits = r.get("result", {}).get("result", [])
    if not hits:
        continue
    src, _ = call("Debugger.getScriptSource", {"scriptId": s["scriptId"]})
    lines = src["result"]["scriptSource"].split("\n")
    for h in hits[:6]:
        line = lines[h["lineNumber"]]
        pos = line.find(needle)
        while pos != -1:
            where = f"---- {s['url'][-80:]} line {h['lineNumber']} col {pos}"
            if a.module:
                end = line.find('__d("', pos + len(needle))
                found.append(where + "\n" + line[pos: end if end != -1 else len(line)])
                break
            found.append(where + "\n" + line[max(0, pos - a.context): pos + a.context])
            pos = line.find(needle, pos + 1)
    if a.module and found:
        break
call("Debugger.disable")
ws.close()

text = "\n".join(found) if found else f"not found: {needle}"
if a.out:
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"{len(found)} hit(s), {len(text):,} chars written to {a.out}")
else:
    print(text)
