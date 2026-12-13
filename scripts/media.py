"""Download and decrypt media from messages in a load_chat.js dump, out of the running WhatsApp.

    python -X utf8 media.py DUMP --out DIR [--chat K|ID] [--types ptt,audio,image] [--since DATE]
                                [--last N] [--idx 12,15] [--mine] [--max-mb 25]

Default: the other side's voice notes, audio and pictures. --idx picks message numbers (#n from
fmt_chat.py) of any media type; --mine also takes the user's own media. Files are named
K_N_type.ext (K = chat index in the dump, N = message number) so transcripts line up with
fmt_chat.py. Run load_chat.js in the same WhatsApp session first: it keeps the media reachable.
DIR should be a folder of its own - it will hold files other people sent.
"""
import argparse
import base64
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cdp import run  # noqa: E402
from fmt_chat import pick_chats, to_epoch  # noqa: E402

JS = r"""
const C = window.require('WAWebCollections');
const m = (window.__wa_pins && window.__wa_pins.get(ARG.id)) || C.Msg.get(ARG.id);
if (!m) return {err: 'message not loaded in this WhatsApp session - run load_chat.js again'};
if (ARG.maxBytes && m.size && m.size > ARG.maxBytes) return {err: `too big: ${(m.size / 1e6).toFixed(1)} MB (raise --max-mb)`};
if (!m.directPath && !m.mediaKey) return {err: 'no media on this message'};
const D = window.require('WAWebDownloadManager').downloadManager;
const Q = window.require('WAWebStartMediaDownloadQpl');
// Media over about a month old is gone from the server, and waiting for the phone to send it again can hang forever.
const within = (p, s) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error(`no answer in ${s} s`)), s * 1000))]);
const get = () => D.downloadAndMaybeDecrypt({
  downloadQpl: Q.startMediaDownloadQpl({entryPoint: 'MediaDownload'}),
  directPath: m.directPath, encFilehash: m.encFilehash, filehash: m.filehash, mediaKey: m.mediaKey,
  mediaKeyTimestamp: m.mediaKeyTimestamp, type: m.type, mimetype: m.mimetype, signal: new AbortController().signal});
let buf, note = null;
try { buf = await within(get(), 60); } catch (e) {
  note = 'first try failed (' + String(e).slice(0, 100) + '); asked the phone to re-upload';
  try { await within(m.downloadMedia({downloadEvenIfExpensive: true, rmrReason: 1, isUserInitiated: true}), 20); } catch (e2) {}
  try { buf = await within(get(), 60); } catch (e3) { return {err: 'download failed: ' + String(e3).slice(0, 200)}; }
}
const u8 = new Uint8Array(buf);
let s = '';
for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
return {mime: m.mimetype || '', size: u8.length, note, b64: btoa(s)};
"""

MEDIA = {"ptt", "audio", "image", "video", "ptv", "document", "sticker"}
EXT = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/aac": "aac",
       "audio/amr": "amr", "audio/wav": "wav", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
       "image/gif": "gif", "video/mp4": "mp4", "application/pdf": "pdf"}


def safe(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip() or "file"


def main():
    p = argparse.ArgumentParser(description="Download media from messages in a load_chat.js dump.")
    p.add_argument("dump")
    p.add_argument("--out", required=True, help="folder for the files (its own folder)")
    p.add_argument("--chat", help="chat index in the dump, or chat id (default: all)")
    p.add_argument("--types", default="ptt,audio,image", help="message types to take (default ptt,audio,image)")
    p.add_argument("--since", help="only messages from this date (YYYY-MM-DD[THH:MM], local) or epoch")
    p.add_argument("--last", type=int, help="only the last N matching messages")
    p.add_argument("--idx", help="message numbers (#n), comma separated - any media type")
    p.add_argument("--mine", action="store_true", help="include the user's own media")
    p.add_argument("--max-mb", type=float, default=25)
    a = p.parse_args()
    with open(a.dump, encoding="utf-8") as f:
        dump = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    types = set(a.types.split(","))
    idx = {int(x) for x in a.idx.split(",")} if a.idx else None
    since = to_epoch(a.since)
    todo = []
    for k in pick_chats(dump, a.chat):
        for n, m in enumerate(dump["chats"][k].get("msgs", [])):
            if idx is not None:
                if n in idx and m["type"] in MEDIA:
                    todo.append((k, n, m))
                continue
            if m["type"] not in types or (m["me"] and not a.mine) or (since and m["t"] < since):
                continue
            todo.append((k, n, m))
    if a.last:
        todo = todo[-a.last:]
    print(f"{len(todo)} media messages")
    for k, n, m in todo:
        stem = f"{k}_{n}_{m['type']}"
        done = glob.glob(os.path.join(a.out, glob.escape(stem) + "*"))
        if done:
            print(f"#{n} already there: {os.path.basename(done[0])}")
            continue
        r = run(JS, {"id": m["id"], "maxBytes": int(a.max_mb * 1e6)})
        if not r or r.get("err"):
            print(f"#{n} {m['type']} FAILED: {r and r.get('err')}", flush=True)
            continue
        mime = (r.get("mime") or "").split(";")[0].strip()
        ext = EXT.get(mime) or (os.path.splitext(m.get("file") or "")[1].lstrip(".") or "bin")
        if m.get("file"):
            fname = f"{stem}_{safe(m['file'])}"
            if not fname.lower().endswith("." + ext.lower()):
                fname += "." + ext
        else:
            fname = f"{stem}.{ext}"
        path = os.path.join(a.out, fname)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["b64"]))
        print(f"#{n} {fname}  {r['size']:,} bytes" + (f"  ({r['note']})" if r.get("note") else ""), flush=True)


if __name__ == "__main__":
    main()
