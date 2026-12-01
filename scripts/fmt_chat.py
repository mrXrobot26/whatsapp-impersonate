"""Turn a load_chat.js dump into numbered, readable text.

    python -X utf8 fmt_chat.py DUMP [--chat K|ID] [--since DATE] [--last N]
                                    [--transcripts FILE ...] [--stats] [--out FILE]

Lines look like `#n 21:07 THEM: text`. n is the message's number in that chat, the number a reply
quotes in replies.json. Line breaks inside a message show as ⏎. Voice notes show their transcript
when --transcripts (a transcripts.json from transcribe.py) is given. --stats adds how the user
writes in this chat: length, lines, emojis, laughs, punctuation, frequent words, recent examples.
"""
import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter
from datetime import datetime


def to_epoch(v):
    if v in (None, ""):
        return None
    if re.fullmatch(r"\d+", str(v)):
        return int(v)
    return int(datetime.fromisoformat(v).timestamp())


def is_emoji(ch):
    o = ord(ch)
    return (o >= 0x1F300 and not 0x1F3FB <= o <= 0x1F3FF) or 0x2600 <= o <= 0x27BF


def one_line(text):
    return " ⏎ ".join(s.strip() for s in (text or "").replace("\r", "").strip().split("\n") if s.strip())


def body(m, transcript=None):
    """Readable one-line version of a message."""
    t, text = m.get("type"), one_line(m.get("text"))
    extra = (" " + text) if text else ""
    if t == "chat":
        s = text
    elif t in ("ptt", "audio"):
        d = int(m.get("dur") or 0)
        s = f"🎤 {d // 60}:{d % 60:02d}" + (f" {m['file']}" if m.get("file") else "") + extra
    elif t == "image":
        s = "🖼" + extra
    elif t in ("video", "ptv"):
        s = "🎬" + extra
    elif t == "document":
        s = f"📄 {m.get('file') or ''}" + extra
    elif t == "sticker":
        s = "[sticker]"
    elif t == "revoked":
        s = "[deleted]"
    elif t == "location":
        s = "📍 location" + extra
    elif t in ("vcard", "multi_vcard"):
        s = "👤 contact card"
    elif t == "poll_creation":
        s = "📊 poll" + extra
    elif t == "call_log":
        s = "📞 call"
    else:
        s = f"[{t}]" + extra
    if transcript:
        s += f" «{transcript}»"
    if m.get("q"):
        s = f"↪«{m['q'][:70]}» " + s
    if m.get("fwd"):
        s = "[fwd] " + s
    return s


def load_transcripts(paths):
    """{(chat index, message number): text} from transcribe.py output (files named K_N_...)."""
    out = {}
    for p in paths or []:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        for name, v in data.items():
            m = re.match(r"(\d+)_(\d+)_", name)
            if m:
                out[(int(m.group(1)), int(m.group(2)))] = v.get("text") if isinstance(v, dict) else v
    return out


def pick_chats(dump, chat):
    chats = dump["chats"]
    if chat is None:
        return list(range(len(chats)))
    if re.fullmatch(r"\d+", str(chat)):
        return [int(chat)]
    return [k for k, c in enumerate(chats) if c.get("id") == chat]


def stats(msgs):
    mine = [m for m in msgs if m["me"] and m["type"] == "chat" and (m.get("text") or "").strip()]
    theirs = [m for m in msgs if not m["me"] and m["type"] == "chat" and (m.get("text") or "").strip()]
    if not mine:
        return ["-- stats: no text messages from the user in what was loaded --"]
    words = sorted(len(m["text"].split()) for m in mine)
    lines = [m["text"].strip().count("\n") + 1 for m in mine]
    emo = Counter(ch for m in mine for ch in m["text"] if is_emoji(ch))
    with_emoji = sum(1 for m in mine if any(is_emoji(ch) for ch in m["text"]))
    punct = {p: sum(m["text"].count(p) for m in mine) for p in [".", "،", ",", "؟", "?", "!", "(", "-"]}
    vocab = Counter(w for m in mine for w in re.findall(r"\w+", re.sub(r"\S*https?://\S+|www\.\S+", " ", m["text"].lower()))
                    if not w.isdigit())
    their_words = statistics.median(len(m["text"].split()) for m in theirs) if theirs else "-"
    out = [
        f"-- how the user writes in this chat: {len(mine)} texts from them, {len(theirs)} from the other side --",
        f"words per message: median {statistics.median(words):g}, 90% at or under {words[int(len(words) * 0.9) - 1 if len(words) > 1 else 0]}"
        f" (the other side: median {their_words})",
        f"multi-line messages: {sum(1 for x in lines if x > 1) * 100 // len(lines)}%, longest {max(lines)} lines",
        f"emoji in {with_emoji * 100 // len(mine)}% of messages; most used: "
        + (" ".join(f"{e}×{n}" for e, n in emo.most_common(8)) or "none"),
        f"laughs: ههه in {sum(1 for m in mine if 'ههه' in m['text'])} messages, 😂 in {sum(1 for m in mine if '😂' in m['text'])}",
        "punctuation, total: " + (", ".join(f"{p} ×{n}" for p, n in punct.items() if n) or "none"),
        "frequent words: " + " ".join(w for w, _ in vocab.most_common(35)),
        "the user's latest messages here:",
    ]
    out += [f"   {one_line(m['text'])}" for m in mine[-12:]]
    longest = sorted(mine, key=lambda m: len(m["text"].split()), reverse=True)[:3]
    if longest and len(longest[0]["text"].split()) > 2 * statistics.median(words) + 15:
        # How the user writes when they explain something at length (instructions, a plan): the
        # model for a how-to in this chat, which looks nothing like their usual short lines.
        out.append("the user's longest messages here (their format for long explanations):")
        out += [f"   #{msgs.index(m)} ({len(m['text'].split())} words) {one_line(m['text'])[:500]}" for m in longest]
    return out


def render(dump, ks, since=None, last=None, transcripts=None, with_stats=False):
    out = []
    for k in ks:
        c = dump["chats"][k]
        if "msgs" not in c:
            out.append(f"== [{k}] {c.get('id')}: {c.get('err')}")
            continue
        msgs = c["msgs"]
        idx = [n for n, m in enumerate(msgs) if not since or m["t"] >= since]
        if last:
            idx = idx[-last:]
        out.append(f"== [{k}] {c.get('name')} | {c.get('kind')} | id {c['id']} | {c.get('loaded')} loaded"
                   f"{' (whole chat)' if c.get('reachedStart') else ''} | showing {len(idx)} | unread {c.get('unread')}")
        if with_stats:
            out += stats(msgs)
            out.append("")
        day = None
        for n in idx:
            m = msgs[n]
            dt = datetime.fromtimestamp(m["t"])
            if dt.date() != day:
                day = dt.date()
                out.append(f"---- {dt:%a %d/%m/%Y} ----")
            who = "ME" if m["me"] else (m.get("from") or "THEM")
            out.append(f"#{n} {dt:%H:%M} {who}: {body(m, (transcripts or {}).get((k, n)))}")
        out.append("")
    return out


def main():
    p = argparse.ArgumentParser(description="Numbered readable text from a load_chat.js dump.")
    p.add_argument("dump")
    p.add_argument("--chat", help="chat index in the dump, or chat id (default: all)")
    p.add_argument("--since", help="show messages from this date (YYYY-MM-DD[THH:MM], local) or epoch")
    p.add_argument("--last", type=int, help="show only the last N messages")
    p.add_argument("--transcripts", nargs="*", help="transcripts.json file(s) from transcribe.py")
    p.add_argument("--stats", action="store_true", help="add how the user writes in this chat")
    p.add_argument("--out", help="write here instead of printing")
    a = p.parse_args()
    with open(a.dump, encoding="utf-8") as f:
        dump = json.load(f)
    ks = pick_chats(dump, a.chat)
    if not ks:
        sys.exit(f"no chat {a.chat!r} in {a.dump}")
    lines = render(dump, ks, to_epoch(a.since), a.last, load_transcripts(a.transcripts), a.stats)
    text = "\n".join(lines)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {len(lines)} lines to {a.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
