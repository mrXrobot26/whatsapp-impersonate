"""Run a JavaScript file inside WhatsApp Desktop's page over the local DevTools port.

    python -X utf8 cdp.py FILE.js [--arg JSON | --arg-file FILE] [--out FILE] [--port 9333]

The file's code runs inside an async function: use `await` and `return` a JSON-serialisable
value. `ARG` holds the parsed --arg value (null when none). The first call after WhatsApp starts
waits (up to ~2 min) until the chat list has finished loading.
WhatsApp must have been started with `restart_whatsapp.ps1 -Mode cdp`.
"""
import argparse
import json
import sys
import urllib.request

import websocket

PORT = 9333

READY = r"""
if (!window.__wa_ready) {
  for (let i = 0, last = -1, same = 0; i < 170; i++) {
    let n = -1;
    try { n = window.require('WAWebCollections').Chat.getModelsArray().length; } catch (e) {}
    if (n > 0 && n === last) { if (++same >= 3) break; } else { same = 0; }
    last = n;
    await new Promise(r => setTimeout(r, 700));
  }
  window.__wa_ready = true;
}
"""


def page_ws(port=PORT):
    try:
        targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5))
    except OSError as e:
        raise SystemExit(f"debug port {port} is not open ({e}). Run restart_whatsapp.ps1 -Mode cdp first.")
    for t in targets:
        if t.get("type") == "page" and t.get("url", "").startswith("https://web.whatsapp.com"):
            return t["webSocketDebuggerUrl"]
    raise SystemExit("WhatsApp's page is not on the debug port yet; wait a few seconds and retry.")


def run(js, arg=None, port=PORT, timeout=1800):
    """Evaluate `js` (the body of an async function, with ARG = arg) and return its value."""
    expr = ("(async () => {\nconst ARG = " + json.dumps(arg, ensure_ascii=False) + ";\n"
            + READY + "\n" + js + "\n})()")
    ws = websocket.create_connection(page_ws(port), timeout=timeout, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                            "params": {"expression": expr, "awaitPromise": True, "returnByValue": True}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                break
    finally:
        ws.close()
    if "error" in msg:
        raise RuntimeError("CDP error: " + json.dumps(msg["error"], ensure_ascii=False))
    res = msg.get("result", {})
    if "exceptionDetails" in res:
        d = res["exceptionDetails"]
        text = (d.get("exception") or {}).get("description") or d.get("text") or json.dumps(d, ensure_ascii=False)
        raise RuntimeError("JS error: " + text[:3000])
    return res.get("result", {}).get("value")


def summary(value):
    """Short description of a saved result (dumps and chat lists)."""
    if not (isinstance(value, dict) and isinstance(value.get("chats"), list)):
        return ""
    lines = []
    for k, c in enumerate(value["chats"]):
        if "err" in c:
            lines.append(f"[{k}] {c.get('id')}: {c['err']}")
        elif "msgs" in c:
            lines.append(f"[{k}] {c.get('name') or c.get('id')}: {len(c['msgs'])} msgs "
                         f"({c.get('loaded')} loaded{', whole chat' if c.get('reachedStart') else ''})")
        else:
            lines.append(f"[{k}] {c.get('name')} | {c.get('kind')} | {c.get('when')} | unread {c.get('unread')} | {c.get('last')}")
    more = f"\n... {len(lines) - 40} more" if len(lines) > 40 else ""
    return "\n".join(lines[:40]) + more


def main():
    p = argparse.ArgumentParser(description="Run a JS file in WhatsApp Desktop's page.")
    p.add_argument("file")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--arg", help="JSON value passed to the script as ARG")
    g.add_argument("--arg-file", help="file holding the JSON value for ARG")
    p.add_argument("--out", help="save the result here instead of printing it")
    p.add_argument("--port", type=int, default=PORT)
    a = p.parse_args()
    arg = None
    if a.arg is not None:
        arg = json.loads(a.arg)
    elif a.arg_file:
        with open(a.arg_file, encoding="utf-8") as f:
            arg = json.load(f)
    with open(a.file, encoding="utf-8") as f:
        js = f.read()
    try:
        value = run(js, arg, a.port)
    except RuntimeError as e:
        sys.exit(str(e))
    text = json.dumps(value, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"saved {len(text):,} chars to {a.out}")
        s = summary(value)
        if s:
            print(s)
    else:
        print(text)


if __name__ == "__main__":
    main()
