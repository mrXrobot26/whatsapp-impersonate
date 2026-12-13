"""Preview, check and send approved WhatsApp replies through WhatsApp Desktop (debug port 9333).

    python -X utf8 send.py preview REPLIES [--out FILE] [--compact] [--popup]
    python -X utf8 send.py check   REPLIES [--only 0,3] [--ignore-new] [--allow-stale]
    python -X utf8 send.py send    REPLIES [--only 0,3] [--ignore-new] [--allow-stale] [--gap 3-7] [--auto]
    python -X utf8 send.py acks    REPLIES

REPLIES is a JSON file:
    {"dump": "<load_chat.js dump>",
     "replies": [{"chat": 0, "quote": 1532, "text": "..."},
                 {"chat": "<chat id>", "quote": null, "text": "...", "dump": "<other dump>", "group_ok": true},
                 {"chat": 0, "quote": null, "image": "shots/1.png", "text": "caption, may be empty", "howto": true},
                 {"chat": 0, "quote": 1532, "voice": "voice/r0.mp3", "text": "the words spoken in it"}]}
`chat` = the chat's index in the dump or its id; `quote` = the #n number from fmt_chat.py (null: no quote).
`image` = a picture to send (path absolute or relative to REPLIES); `text` is then its caption. Replies
go out in file order, so a text followed by its pictures arrives in that order.
`voice` = audio in the user's own cloned voice, sent as a voice note; `text` is then the words spoken
in it. The text is shown and logged, never sent. The user approves the recording itself, so a file
that changes after the preview is refused, and auto mode never sends voice.
`howto` = step-by-step instructions the user asked for: the short-line style warnings (length, list,
brackets, full stops) are off for that reply; the others still apply.
Mentions (groups, text replies): write `@<number>` in `text`, where the number is the member's id user
part (e.g. `@123456789012345` for 123456789012345@lid). WhatsApp keeps that in the body and shows it as
@Name. Every number must be a member of that group, or check/send refuse the reply (`bad_mention`).

preview  offline: writes REPLIES.preview.md for the user and prints style warnings. It also records
         what it showed in REPLIES.previewed.json. --popup prints the drafts as one plain block (and
         writes REPLIES.popup.txt) to paste verbatim into an approval popup.
check    live, sends nothing: is each reply ready, did the user already answer, did they write again.
send     sends the replies not sent yet, 3-7 s apart, as quoted replies; verifies each one and stops
         on anything it cannot verify. It refuses to start if any reply differs from the last preview,
         because the user's go covers only what they saw. Every result goes to REPLIES.sent.json, so a
         rerun never repeats a reply. A chat where the user wrote after the dump was taken is skipped
         (answered from the phone); so is one where the other side wrote again, unless --ignore-new.
         Messages this tool sent (any *.sent.json beside REPLIES) don't count as the user's answers.
         --auto is auto mode: the user gave the go up front, so nobody reads the drafts first. The
         texts still need a preview, send refuses to start while any reply has a style warning, and
         each send is logged with "auto": true.
acks     delivery state of what was sent (1 sent, 2 delivered, 3 read, 4 played).
"""
import argparse
import base64
import hashlib
import json
import mimetypes
import os
import random
import re
import statistics
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import voice as vo  # noqa: E402
from cdp import run  # noqa: E402
from fmt_chat import body, is_emoji, one_line  # noqa: E402

DONE = {"sent", "sent_unverified", "already_sent"}

JS = r"""
const C = window.require('WAWebCollections');
const L = window.require('WAWebChatLoadMessages');
const E = ARG;
const REAL = new Set(['chat', 'image', 'video', 'ptv', 'ptt', 'audio', 'sticker', 'document', 'vcard',
                      'multi_vcard', 'location', 'revoked', 'poll_creation']);
const brief = m => `${m.id.fromMe ? 'ME' : 'THEM'} [${m.type}] ` + String((m.type === 'chat' ? m.body : m.caption) || '').slice(0, 80);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const chat = C.Chat.get(E.chat);
if (!chat) return {status: 'no_chat'};
const isGroup = chat.id.server === 'g.us';
let q = null;
if (E.quote_id) {
  q = C.Msg.get(E.quote_id) || chat.msgs.get(E.quote_id) || null;
  for (let k = 0; !q && k < 150; k++) {
    let got;
    try { got = await L.loadEarlierMsgs({chat}); } catch (e) { break; }
    q = C.Msg.get(E.quote_id) || chat.msgs.get(E.quote_id) || null;
    if (!got || !got.length) break;
  }
}
const msgs = chat.msgs.getModelsArray();
const newest = msgs.reduce((x, m) => Math.max(x, m.t || 0), 0);
// Replies this tool already sent (from the log) are not "the user answered from the phone":
// without this, a second reply to the same chat is skipped as soon as the first one goes out.
const OWN = new Set(E.own_ids || []);
const after = msgs.filter(m => (m.t || 0) > E.last_t && REAL.has(m.type) && !OWN.has(m.id.toString()));
const mineAfter = after.filter(m => m.id.fromMe), theirsAfter = after.filter(m => !m.id.fromMe);
const info = {quote: E.quote_id ? !!q : null, group: isGroup, stale: (chat.t || 0) > newest,
              unread: chat.unreadCount || 0, mineAfter: mineAfter.map(brief), theirsAfter: theirsAfter.map(brief)};
const same = s => String(s || '').trim() === String(E.text).trim();
// A voice note has no text to compare, so it never counts as "already sent": the log handles reruns.
const isThis = m => E.voice ? false
                  : E.image ? (m.type === 'image' && !!String(E.text).trim() && same(m.caption))
                            : (m.type === 'chat' && same(m.body));
if (mineAfter.some(isThis)) return {...info, status: 'already_sent'};
if (mineAfter.length) return {...info, status: 'you_replied'};
if (E.quote_id && !q) return {...info, status: 'no_quote'};
if (isGroup && !E.group_ok) return {...info, status: 'group_needs_ok'};
// "@<number>" mentions that group member: the body keeps the number, mentionedJidList holds the wid.
const mentionUsers = E.voice ? [] : [...new Set([...String(E.text).matchAll(/@(\d{5,})/g)].map(x => x[1]))];
const members = isGroup && chat.groupMetadata ? chat.groupMetadata.participants.getModelsArray() : [];
const mentions = [];
for (const u of mentionUsers) {
  const p = members.find(p => p.id.user === u);
  if (!p || E.image) return {...info, status: 'bad_mention', mention: u};
  mentions.push(p.id);
}
info.mentions = mentions.map(w => w.toString());
if (info.stale && !E.allow_stale) return {...info, status: 'stale'};
if (theirsAfter.length && !E.allow_new) return {...info, status: 'they_wrote_again'};
const sending = E.mode === 'send' && E.confirm === 'SEND';
// The media editor's own path: OpaqueData -> prepRawMedia -> MediaPrep.sendToChat, which uploads the
// file and then sends it. It resolves to {messageSendResult: 'OK', msg} on success. Everything up to
// waitForPrep() stays on this PC.
const prepare = async (f, params) => {
  const bin = atob(f.b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const file = new File([bytes], f.name, {type: f.mime});
  const opaque = await window.require('WAWebMediaOpaqueData').createFromData(file, file.type);
  const prep = window.require('WAWebPrepRawMedia').prepRawMedia(opaque, params);
  return {prep, data: await prep.waitForPrep()};
};
// A voice note is prepared in check too (nothing is uploaded), so a file WhatsApp would send as an
// ordinary audio attachment is caught before the real send.
let voicePrep = null;
if (E.voice) {
  if (!E.voice.b64) return {...info, status: 'no_voice_bytes'};
  voicePrep = await prepare(E.voice, {isPtt: true});
  const d = voicePrep.data;
  info.voice = {type: d ? d.type : null, duration: d ? d.duration : null, ownWaveform: !!(d && d.waveform)};
  if (!d || d.type !== 'ptt') return {...info, status: 'not_a_voice_note'};
  if (!d.waveform) d.waveform = new Uint8Array(E.voice.waveform);
}
if (!sending) return {...info, status: 'ready'};
const U = window.require('WAWebUpdateUnreadChatAction');
const t0 = Math.floor(Date.now() / 1000) - 120;
let sent = null, result = null;
if (E.voice) {
  const res = await voicePrep.prep.sendToChat({chat, options: q ? {quotedMsg: q} : {}});
  result = res ? res.messageSendResult : null;
  sent = (res && res.msg) || chat.msgs.getModelsArray().find(
    m => m.id.fromMe && m.type === 'ptt' && (m.t || 0) >= t0) || null;
  for (let k = 0; k < 120 && sent && result === 'OK' && (sent.ack || 0) < 1; k++) await sleep(500);
  if (sent) info.voice = {...info.voice, sentAs: sent.type, sentDuration: Number(sent.duration) || null};
} else if (E.image) {
  if (!E.image.b64) return {...info, status: 'no_image_bytes'};
  const {prep} = await prepare(E.image, {});
  const options = {};
  if (String(E.text).trim()) options.caption = E.text;
  if (q) options.quotedMsg = q;
  const res = await prep.sendToChat({chat, options});
  result = res ? res.messageSendResult : null;
  sent = (res && res.msg) || chat.msgs.getModelsArray().find(
    m => m.id.fromMe && m.type === 'image' && same(m.caption) && (m.t || 0) >= t0) || null;
  for (let k = 0; k < 120 && sent && result === 'OK' && (sent.ack || 0) < 1; k++) await sleep(500);
} else {
  const S = window.require('WAWebSendTextMsgChatAction');
  const opts = q ? {quotedMsg: q} : {};
  if (mentions.length) opts.mentionedJidList = mentions;
  await S.sendTextMsgToChat(chat, E.text, opts);
  for (let k = 0; k < 40 && !sent; k++) {
    sent = chat.msgs.getModelsArray().find(m => m.id.fromMe && m.type === 'chat' && m.body === E.text && (m.t || 0) >= t0) || null;
    if (!sent) await sleep(250);
  }
}
let seen = true;
try { await U.sendSeen({chat, afterAvailable: false}); } catch (e) { seen = String(e).slice(0, 150); }
const status = (E.image || E.voice) && result !== 'OK' ? 'send_failed' : (sent ? 'sent' : 'sent_unverified');
const got = sent ? (sent.mentionedJidList || []).map(w => w.toString()) : [];
return {...info, status, result, id: sent ? sent.id.toString() : null,
        ack: sent ? sent.ack : null, quoteOk: q ? (sent ? sent.quotedStanzaID === q.id.id : null) : null, seen,
        mentionOk: mentions.length ? (sent ? info.mentions.every(w => got.includes(w)) : null) : null};
"""

FORMAL = ["بالتأكيد", "يسعدني", "بكل سرور", "أتمنى لك", "اتمنى لك التوفيق", "لا تتردد", "لمشاركتك",
          "عزيزي", "مرحباً", "في الختام", "بالإضافة إلى", "علاوة على", "من فضلك", "شكراً"]
HEARTS = "❤♥😍💕🩵💙💜🤍😘🥰💖💗💓💞💘🧡💛💚🖤"
FEMININE = ["فيكي", "تسلمي", "ليكي", "عليكي", "عندك يا استاذه", "يا انسه", "يا استاذه", "حبيبتي"]


def load_items(path):
    """Resolve REPLIES into one dict per reply with chat id, quote id, snapshot time and context."""
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    dumps = {}

    def dump(p):
        p = p if os.path.isabs(p) else os.path.join(base, p)
        if p not in dumps:
            with open(p, encoding="utf-8") as f:
                dumps[p] = json.load(f)
        return dumps[p]

    items = []
    for i, r in enumerate(spec["replies"]):
        d = dump(r.get("dump") or spec["dump"])
        chats = d["chats"]
        ref = r["chat"]
        if isinstance(ref, int) or re.fullmatch(r"\d+", str(ref)):
            c = chats[int(ref)]
        else:
            c = next((x for x in chats if x.get("id") == ref), None)
            if c is None:
                sys.exit(f"reply {i}: chat {ref!r} is not in the dump")
        q = r.get("quote")
        qm = c["msgs"][int(q)] if q is not None else None
        text = (r.get("text") or "").strip()
        image = r.get("image")
        voice = r.get("voice")
        if image and voice:
            sys.exit(f"reply {i}: a reply is a picture or a voice note, not both")
        if image:
            image = image if os.path.isabs(image) else os.path.join(base, image)
        elif voice:
            voice = os.path.normpath(voice if os.path.isabs(voice) else os.path.join(base, voice))
            if not text:
                sys.exit(f"reply {i}: a voice reply needs `text`, the words spoken in it")
        elif not text:
            sys.exit(f"reply {i}: no text and no image")
        key = f"{c['id']}|{qm['id'] if qm else ''}|{text}"
        if image:  # text-only keys stay as they were, so old logs still match
            key += f"|img:{os.path.basename(image)}"
        if voice:  # the recording itself is what gets approved, so its bytes are part of the key
            key += f"|voice:{vo.fingerprint(voice)}"
        mine = [len(m["text"].split()) for m in c["msgs"] if m["me"] and m["type"] == "chat" and m.get("text", "").strip()]
        # group members' names by id number (a group message id ends with its sender's id)
        who = {m["id"].rsplit("_", 1)[-1].split("@")[0]: m["from"] for m in c["msgs"] if m.get("from")}
        items.append({
            "i": i, "chat": c["id"], "name": c.get("name") or c["id"], "kind": c.get("kind"),
            "quote_id": qm["id"] if qm else None,
            "quote_view": (("ME" if qm["me"] else (qm.get("from") or "THEM")) + " "
                           + datetime.fromtimestamp(qm["t"]).strftime("%d/%m %H:%M") + ": " + body(qm)) if qm else None,
            "text": text, "last_t": c.get("newest_t") or max((m["t"] for m in c["msgs"]), default=0),
            "group_ok": bool(r.get("group_ok")), "median_words": statistics.median(mine) if mine else None,
            "image": image, "voice": voice, "voice_s": vo.seconds(voice) if voice else None,
            "howto": bool(r.get("howto")),
            "mentions": [] if voice else [(u, who.get(u)) for u in dict.fromkeys(re.findall(r"@(\d{5,})", text))],
            "key": hashlib.sha1(key.encode("utf-8")).hexdigest()[:12],
        })
    return items


def voice_warnings(x):
    """Problems in a voice reply: the file, its length, and text that sounds wrong when spoken."""
    t, w = x["text"], []
    if not os.path.exists(x["voice"]):
        w.append("voice file not found")
    elif x["voice_s"] is None:
        w.append("voice file is not readable audio")
    elif x["voice_s"] > 45:
        w.append(f"{x['voice_s']:.0f} s long; keep voice replies under 45 s")
    short = sorted(set(re.findall(r"(?<!\w)[عفي](?!\w)", t)))
    if short:
        w.append("typed shorthand is read out as a letter: " + " ".join(f"«{c}»" for c in short))
    if any(is_emoji(ch) for ch in t):
        w.append("emoji in spoken text; use a tag like [laughs]")
    if re.search(r"@\d{5,}", t):
        w.append("a mention can't be spoken")
    w += [f"formal «{f}»" for f in FORMAL if f in t]
    if x["kind"] == "group" and not x["group_ok"]:
        w.append('group chat: needs "group_ok": true')
    return w


def clock(s):
    return f"{int(round(s)) // 60}:{int(round(s)) % 60:02d}" if s else "?"


def warnings(x):
    if x["voice"]:
        return voice_warnings(x)
    t, w = x["text"], []
    n = len(t.split())
    med = x["median_words"]
    if not x["howto"]:  # a how-to is long and structured on purpose
        if med and n > max(3 * med, med + 12):
            w.append(f"{n} words; the user usually writes ~{med:g} here")
        if re.search(r"^\s*([-•*]|\d+[.)])\s", t, re.M):
            w.append("looks like a list")
        if re.search(r"[()\[\]]", t):
            w.append("brackets")
        if t.count(".") >= 2:
            w.append("full stops")
    if any(ch in t for ch in "—–;؛"):
        w.append("dash or semicolon")
    if re.search(r"[ً-ْ]", t):
        w.append("tashkeel")
    w += [f"formal «{f}»" for f in FORMAL if f in t]
    if any(f in t for f in FEMININE) and any(h in t for h in HEARTS):
        w.append("heart in a reply to a woman")
    if x["kind"] == "group" and not x["group_ok"]:
        w.append('group chat: needs "group_ok": true')
    w += [f"@{u} is nobody who wrote in this dump" for u, name in x["mentions"] if not name]
    if x["mentions"] and x["image"]:
        w.append("mentions work in text replies only")
    return w


def mention_line(x):
    return "منشن: " + "، ".join(f"@{u} = {name or '?'}" for u, name in x["mentions"]) if x["mentions"] else ""


def cmd_preview(items, a):
    out = a.out or os.path.splitext(a.replies)[0] + ".preview.md"
    compact = a.compact or len(items) > 15
    lines = [f"# Replies to review: {len(items)}", "", "Nothing has been sent yet.", ""]
    flagged = 0
    for x in items:
        w = warnings(x)
        flagged += bool(w)
        warn = ("  ⚠ " + "; ".join(w)) if w else ""
        img = ""
        if x["image"]:
            img = "🖼 " + os.path.basename(x["image"]) + ("" if os.path.exists(x["image"]) else " ⚠ FILE NOT FOUND")
        if x["voice"]:
            img = f"🎤 {os.path.basename(x['voice'])} {clock(x['voice_s'])}"
        if compact:
            lines.append(f"{x['i']}. {x['name'][:28]} ← {img + ' ' if img else ''}{one_line(x['text'])}{warn}")
        else:
            lines += [f"### {x['i']}. {x['name']}", ""]
            if x["quote_view"]:
                lines += [f"↪ {x['quote_view'][:300]}", ""]
            if img:
                lines += [f"{img} ([open](<{x['image'] or x['voice']}>))" + (" اسمعه قبل ما توافق" if x["voice"] else ""), ""]
            if x["mentions"]:
                lines += [mention_line(x), ""]
            lines += ["> " + ln if ln.strip() else ">" for ln in x["text"].split("\n")]
            if warn:
                lines += ["", warn.strip()]
            lines.append("")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(previewed_path(a.replies), "w", encoding="utf-8") as f:
        json.dump({"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "keys": {x["key"]: x["i"] for x in items}}, f, indent=1)
    print(f"preview: {out}  ({len(items)} replies, {flagged} with warnings)")
    for x in items:
        w = warnings(x)
        if w:
            print(f"  [{x['i']}] {x['name'][:28]}: {'; '.join(w)}")
    if a.popup:
        block = popup_block(items)
        path = os.path.splitext(a.replies)[0] + ".popup.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write(block + "\n")
        print(f"----- popup text ({path}); paste it as is, don't retype -----\n{block}")


def popup_block(items):
    """The drafts as one plain block for an approval popup: exactly the texts that will be sent."""
    parts = []
    for x in items:
        head = f"[{x['i']}]"
        if x["quote_view"]:
            head += " ↪ " + one_line(x["quote_view"])[:70]
        if x["image"]:
            head += " 🖼 " + os.path.basename(x["image"])
        if x["voice"]:
            head += f" 🎤 {clock(x['voice_s'])} اسمعه الأول: {x['voice']}"
        if x["mentions"]:
            head += "\n(" + mention_line(x) + ")"
        parts.append(head + "\n" + x["text"])
    return "\n\n".join(parts)


def previewed_path(replies):
    return os.path.splitext(replies)[0] + ".previewed.json"


def not_previewed(items, replies):
    """Replies that differ from what the last preview showed (or all of them, if never previewed)."""
    p = previewed_path(replies)
    if not os.path.exists(p):
        return [x["i"] for x in items]
    with open(p, encoding="utf-8") as f:
        keys = json.load(f).get("keys", {})
    return [x["i"] for x in items if x["key"] not in keys]


def own_sent_ids(replies):
    """Ids of every message this tool sent, from all *.sent.json logs beside REPLIES. Without this, a
    second replies file for the same chat would read the first file's sends as the user answering."""
    ids = set()
    folder = os.path.dirname(os.path.abspath(replies))
    for name in os.listdir(folder):
        if name.endswith(".sent.json"):
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    ids.update(v["id"] for v in json.load(f).values() if isinstance(v, dict) and v.get("id"))
            except (OSError, ValueError):
                pass
    return ids


def js_arg(x, mode, a, log=None):
    own = sorted(own_sent_ids(a.replies) | {v["id"] for v in (log or {}).values() if v.get("id")})
    arg = {"chat": x["chat"], "quote_id": x["quote_id"], "text": x["text"], "last_t": x["last_t"],
           "group_ok": x["group_ok"], "allow_new": bool(getattr(a, "ignore_new", False)),
           "allow_stale": bool(getattr(a, "allow_stale", False)), "mode": mode,
           "confirm": "SEND" if mode == "send" else None, "own_ids": own, "image": None, "voice": None}
    if x["voice"]:  # check needs the bytes too: it prepares the voice note without sending it
        v = vo.to_voice_note(x["voice"])
        arg["voice"] = {"name": os.path.splitext(os.path.basename(x["voice"]))[0] + ".ogg", "mime": vo.MIME,
                        "seconds": v["seconds"], "waveform": v["waveform"],
                        "b64": base64.b64encode(v["bytes"]).decode("ascii")}
    if x["image"]:
        arg["image"] = {"name": os.path.basename(x["image"]),
                        "mime": mimetypes.guess_type(x["image"])[0] or "image/jpeg"}
        if mode == "send":  # the bytes travel only when actually sending
            with open(x["image"], "rb") as f:
                arg["image"]["b64"] = base64.b64encode(f.read()).decode("ascii")
    return arg


def line(x, r):
    s = f"[{x['i']}] {x['name'][:26]:<26} {r.get('status'):<16}"
    if x.get("image"):
        s += f" 🖼 {os.path.basename(x['image'])}"
    if x.get("voice"):
        s += f" 🎤 {os.path.basename(x['voice'])} {clock(x['voice_s'])}"
        if r.get("voice"):
            s += " " + json.dumps(r["voice"], ensure_ascii=False)
    if r.get("status") in ("sent", "send_failed"):
        s += f" ack={r.get('ack')} quote={r.get('quoteOk')} seen={r.get('seen')}"
        if r.get("result") is not None:
            s += f" result={r.get('result')}"
        if r.get("mentionOk") is not None:
            s += f" mentions={r.get('mentionOk')}"
    if r.get("status") == "bad_mention":
        s += f" @{r.get('mention')} is not a member of this group"
    for k in ("mineAfter", "theirsAfter"):
        if r.get(k):
            s += f"\n      {k}: " + " | ".join(r[k][:5])
    return s


def selected(items, a):
    if not getattr(a, "only", None):
        return items
    keep = {int(v) for v in a.only.split(",")}
    return [x for x in items if x["i"] in keep]


def log_path(replies):
    return os.path.splitext(replies)[0] + ".sent.json"


def load_log(replies):
    p = log_path(replies)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_log(replies, log):
    with open(log_path(replies), "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)


def cmd_check(items, a):
    counts = {}
    log = load_log(a.replies)
    changed = set(not_previewed(items, a.replies))
    for x in selected(items, a):
        if log.get(x["key"], {}).get("status") in DONE:
            r = {"status": "logged_" + log[x["key"]]["status"]}
        elif x["image"] and not os.path.exists(x["image"]):
            r = {"status": "no_image_file"}
        elif x["voice"] and x["voice_s"] is None:
            r = {"status": "no_voice_file"}
        else:
            r = run(JS, js_arg(x, "check", a, log))
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        print(line(x, r) + ("   ⚠ not what the last preview showed" if x["i"] in changed else ""), flush=True)
    print("summary:", counts)
    if changed:
        print(f"replies {sorted(changed)} differ from the last preview: send will refuse them until you "
              "run preview again and the user sees it")


def cmd_send(items, a):
    lo, hi = (float(v) for v in a.gap.split("-"))
    log = load_log(a.replies)
    todo = [x for x in selected(items, a) if log.get(x["key"], {}).get("status") not in DONE]
    print(f"to send: {len(todo)}" + (" (auto mode)" if a.auto else ""), flush=True)
    changed = [i for i in not_previewed(todo, a.replies)]
    if changed and a.auto:
        sys.exit(f"replies {changed} are not what the last preview checked (edited after it, or never "
                 "previewed). Auto mode sends only previewed texts: run preview again. Nothing sent.")
    if changed:
        sys.exit(f"replies {changed} are not what the last preview showed (edited after it, or never "
                 "previewed). The user's go covers only what they saw: run preview, show it, get the go "
                 "again. Nothing sent.")
    voiced = [x["i"] for x in todo if x["voice"]]
    if a.auto and voiced:
        sys.exit(f"replies {voiced} are voice notes. Auto mode never sends those: the user has to hear each "
                 "one first. Send them without --auto after the user's go. Nothing sent.")
    if a.auto:  # nobody reads these drafts first, so the style checks are the last line
        flagged = [(x["i"], w) for x in todo for w in [warnings(x)] if w]
        if flagged:
            sys.exit("auto mode sends only replies with no style warnings. Fix these, or take them out "
                     "and leave them for the user. Nothing sent.\n"
                     + "\n".join(f"  [{i}] {'; '.join(w)}" for i, w in flagged))
    missing = [x["i"] for x in todo if x["image"] and not os.path.exists(x["image"])]
    if missing:
        sys.exit(f"image file missing for replies {missing}; nothing sent")
    silent = [x["i"] for x in todo if x["voice"] and x["voice_s"] is None]
    if silent:
        sys.exit(f"voice file missing or unreadable for replies {silent}; nothing sent")
    for n, x in enumerate(todo):
        r = run(JS, js_arg(x, "send", a, log))
        log[x["key"]] = {**r, "i": x["i"], "name": x["name"], "text": x["text"], "auto": a.auto,
                         **({"voice_file": os.path.basename(x["voice"])} if x["voice"] else {}),
                         "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        save_log(a.replies, log)
        print(line(x, r), flush=True)
        if (r["status"] in ("sent_unverified", "send_failed", "no_image_bytes", "bad_mention",
                            "no_voice_bytes", "not_a_voice_note")
                or (r["status"] == "sent" and x["voice"] and (r.get("voice") or {}).get("sentAs") != "ptt")
                or r.get("quoteOk") is False or r.get("mentionOk") is False):
            sys.exit(f"stopped at [{x['i']}] {x['name']}: {r['status']}, quoteOk={r.get('quoteOk')}, "
                     f"mentionOk={r.get('mentionOk')}. Look before going on.")
        if r["status"] == "sent" and n < len(todo) - 1:
            time.sleep(random.uniform(lo, hi))
    states = {}
    for v in log.values():
        states[v["status"]] = states.get(v["status"], 0) + 1
    print("log now:", states)


def cmd_acks(items, a):
    log = load_log(a.replies)
    sent = [v for v in log.values() if v.get("id")]
    if not sent:
        print("nothing sent yet")
        return
    acks = run("const C = window.require('WAWebCollections');"
               "return ARG.map(id => { const m = C.Msg.get(id); return m ? m.ack : null; });",
               [v["id"] for v in sent])
    for v, ack in zip(sent, acks):
        print(f"[{v['i']}] {v['name'][:26]:<26} ack={ack}" + ("  (auto)" if v.get("auto") else ""))
    print("1 sent, 2 delivered, 3 read, 4 played, None = not loaded in this session")


def main():
    p = argparse.ArgumentParser(description="Preview, check and send approved WhatsApp replies.")
    p.add_argument("mode", choices=["preview", "check", "send", "acks"])
    p.add_argument("replies")
    p.add_argument("--out", help="preview: where to write (default REPLIES.preview.md)")
    p.add_argument("--compact", action="store_true", help="preview: one line per reply")
    p.add_argument("--popup", action="store_true", help="preview: also print the drafts as one block for a popup")
    p.add_argument("--only", help="reply numbers, comma separated")
    p.add_argument("--ignore-new", action="store_true", help="send even if the other side wrote after the dump")
    p.add_argument("--allow-stale", action="store_true", help="send even if the newest messages look unloaded")
    p.add_argument("--gap", default="3-7", help="seconds between sends, as MIN-MAX")
    p.add_argument("--auto", action="store_true",
                   help="send: auto mode (go given up front); refuses replies with style warnings")
    a = p.parse_args()
    items = load_items(a.replies)
    {"preview": cmd_preview, "check": cmd_check, "send": cmd_send, "acks": cmd_acks}[a.mode](items, a)


if __name__ == "__main__":
    main()
