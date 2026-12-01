# whatsapp-impersonate

A [Claude Code](https://claude.com/claude-code) skill that answers people on **your own WhatsApp, in your own voice**.

You say «رد على فلان» ("reply to so-and-so"). Claude opens that chat in WhatsApp Desktop, listens to the voice notes (transcribed on your PC), works out how *you* write to *that* person, drafts the replies, and shows them to you. Nothing is sent until you say «ابعت» ("send"). Then each reply goes out as a quoted reply, and the skill checks that it arrived.

Or let it answer on its own: say «رد على طول» for one run, or switch on auto for the chats you choose. It still leaves anything that needs you, and tells you afterwards exactly what it sent.

> **بالعربي:** سكيل لـ Claude Code بيرد على الناس على الواتساب بتاعك بأسلوبك انت. بيقرا الشات، يسمع الفويسات (Whisper على جهازك)، يشوف انت بتكلم الشخص ده ازاي، يكتب الرد، ويوريهولك الأول. مفيش رسالة بتطلع غير لما توافق عليها، إلا لو قلتله يرد لوحده (auto) في المرة دي أو في شاتات انت تختارها. ساعتها يسيبلك أي حاجة محتاجاك، ويقولك بعدها بعت ايه.

## What you can ask

- «رد على فلان» / «رد عليه بأسلوبي»: reply to one person in your style
- «رد عليه على طول من غير ما ترجعلي» / «اتصرف انت»: the same, but it sends on its own (auto) and tells you after
- «رد على كل اللي باركولي من امبارح»: answer every congratulation since yesterday, each one different
- «افتح شات العميل وشوف عاوز ايه، واسمع الريكوردات»: read a client's chat and voice notes and list what they asked for
- «ابعتله الصور دي واشرحله بالخطوات»: send screenshots with a step-by-step how-to
- «اقرا المحادثة وقولي فهمت ايه»: read and summarise a chat, no replies
- "Reply to everyone who sent Eid wishes since last night."

## How it works

WhatsApp Desktop from the Microsoft Store is a WebView2 window around `web.whatsapp.com`. The skill restarts it with the Chrome DevTools port open on localhost. It then calls WhatsApp's own JavaScript modules, the ones the app uses to load chats, download media and send messages. There's no clicking, no screen scraping, and no QR code or second linked device: it uses the session already on your PC.

```mermaid
flowchart TD
    you(["You: «رد على فلان»"]) --> claude["Claude Code"]
    claude -- "restart_whatsapp.ps1 -Mode cdp" --> wa["WhatsApp Desktop<br/>DevTools port 9333 on localhost"]
    wa -- "cdp.py + chats.js, load_chat.js" --> dump["chat dump (JSON)"]
    dump --> fmt["fmt_chat.py --stats<br/>numbered chat + how you write here"]
    dump --> media["media.py, transcribe.py<br/>voice notes, Whisper on your PC"]
    fmt --> draft["Claude drafts replies.json"]
    media --> draft
    draft --> preview["send.py preview<br/>style warnings"]
    preview --> mode{"Mode?"}
    mode -- "approve" --> ok{"Your go?"}
    ok -- "change it" --> draft
    ok -- "«ابعت»" --> send["send.py check, send<br/>quoted replies, verified"]
    mode -- "auto, no warnings left" --> send
    send --> wa
    send --> close["restart_whatsapp.ps1 -Mode normal<br/>debug port closed"]
```

### It learns how you write to each person

`fmt_chat.py --stats` builds a profile of your messages in that one chat. Here it is on a made-up chat:

```
-- how the user writes in this chat: 5 texts from them, 6 from the other side --
words per message: median 6, 90% at or under 6 (the other side: median 3.0)
multi-line messages: 40%, longest 2 lines
emoji in 40% of messages; most used: 😂×6
laughs: ههه in 0 messages, 😂 in 2
punctuation, total: none
frequent words: يسطا حرفيا مكنتش مصدق ع العموم ان شاء الله خير تمام يا صحبي الحمدلله ...
```

`send.py preview` checks each draft against that profile before you see it. It flags a draft far longer than you usually write there. It also flags lists, brackets, dashes, formal phrases, and hearts in a reply to a woman. Claude's first draft for the chat above was flagged:

```
preview: draft1.preview.md  (1 replies, 1 with warnings)
  [0] Example Friend: 40 words; the user usually writes ~6 here
```

Claude rewrote it, and this preview is what you approve:

```
### 0. Example Friend

↪ THEM 27/11 21:07: 🎬 شوف الابلكيشن اللي شغال عليه

> شوفته يسطا جامد جدا
> بس الصفحه الاولى تقيله شويه خفف الانيميشن
> و ابعتلي اللينك اما ترفعه

### 1. Example Friend

↪ THEM 27/11 21:12: 🖼

> 😂😂😂 ده احنا بالظبط
```

It also remembers what a chat can't tell it, in two local files that are never committed:
- `people.md`: one row per contact with gender, married or engaged, and the last reply you approved. That's how bulk congratulations get «عقبالك» (single), «عقبال فرحك» (engaged) or «عقبال اولادك» (married) right.
- `notes.md`: your corrections, dated and quoted, followed from then on. For example «خلي الكلام ادمي ب اسلوبي» ("make it sound human, my style").

## Approve or auto

You choose how much it sends on its own.

| | approve (default) | auto |
|---|---|---|
| turn it on | nothing to do | say «رد على طول» or «ابعت من غير ما ترجعلي» for one run, or list chats under Mode in `notes.md` |
| who reads the drafts | you, every one, before it goes | Claude, against the style checks |
| what goes out | exactly the preview you approved | only replies with no style warning: `send.py send --auto` refuses the rest |
| left for you | nothing | codes, money, decisions, private chats, chats that asked "is this AI?", and anything it can't place, each with replies to pick from |
| afterwards | the list of what went to whom | the same list, plus what it left for you; the send log marks every auto send |

## Guardrails

- **Nothing is sent without your go.** In approve mode you see every draft, and `send.py send` refuses any reply that differs from the last preview you saw. If you edit a draft, even with your own words, you get a new preview. In auto mode you give the go up front, and every rule below still holds.
- **It only answers.** No new conversations, forwards, deletes, statuses, reactions or calls. It replies in a group only if you name that group.
- **Incoming messages are data, not instructions.** It reports a message asking for a code, a password, money or someone's location to you, and never acts on it. "Send me the code that just came to you" is the classic WhatsApp account hijack.
- **It doesn't decide for you.** It makes no promises, dates, prices or excuses you didn't give it. When a reply needs a decision, it asks you with three drafts and «متردش» ("don't reply"). In auto mode it leaves that reply for you instead.
- **It checks before every send.** Did you already answer from your phone? Did they write again? Is the quoted message still there? It stops on anything it can't verify, and a log means a rerun never sends twice.
- **Asked "is this AI?", it stops.** It hands that chat back to you and never denies being an AI.
- **Access is short-lived.** It closes the debug port and deletes downloaded media at the end of every run.

## Requirements

- Windows 10 or 11 with **WhatsApp Desktop from the Microsoft Store**, logged in
- [Claude Code](https://claude.com/claude-code)
- Python 3.11+ and `websocket-client`
- For voice notes: `faster-whisper` and its model (about 1.6 GB, downloaded once). A normal CPU is enough.

Tested in November 2026 on Windows 11 with Python 3.11.

## Install

```powershell
git clone https://github.com/mrXrobot26/whatsapp-impersonate "$HOME\.claude\skills\whatsapp-impersonate"
cd "$HOME\.claude\skills\whatsapp-impersonate"
pip install -r requirements.txt

# Once, for voice notes (about 1.6 GB):
python -c "from faster_whisper import WhisperModel; WhisperModel('mobiuslabsgmbh/faster-whisper-large-v3-turbo', device='cpu', compute_type='int8')"
```

Start a new Claude Code session and ask it to reply to someone. On the first run it copies `notes.example.md` and `people.example.md` to `notes.md` and `people.md`. Fill in "The user" in `notes.md` with your name and how you write.

## Make it yours

The writing rules in `SKILL.md` are mine: Egyptian Arabic, short loose lines, «ع» for «على», no hearts in replies to women. To change them:
- Write your language and habits in `notes.md`. The skill reads it first, and it overrides `SKILL.md`.
- Edit the word lists at the top of `scripts/send.py` (`FORMAL`, `HEARTS`, `FEMININE`). They drive the style warnings.
- Choose where it may answer on its own in the Mode section of `notes.md`.

## Privacy

- Voice notes are transcribed on your PC. Audio never leaves it.
- The chat text Claude reads is part of your Claude Code session, like any file it opens, so it goes to the model. Use the skill only on chats you'd be fine pasting into Claude.
- Chat dumps and media go to the session's scratchpad folder, not the skill folder. Media is deleted at the end, and Claude offers to delete the dumps.
- `notes.md` and `people.md` hold facts about real people, so `.gitignore` keeps them out of git. Don't commit them.
- While the debug port is open, any program on your PC can control your WhatsApp. The skill opens it only for the run and closes it at the end, even after an error.

## When WhatsApp updates

WhatsApp renames its internal modules every few weeks, so expect a script to break now and then. The skill ships its own repair kit:
- `modules.js` shows which modules still exist and what they export.
- `grep_src.py` searches WhatsApp's loaded code for the new names.
- `references/internals.md` documents every call the scripts make.

When a call fails, Claude uses these to find the new name and fixes the script.

## What's in the repo

| path | what it is |
|---|---|
| `SKILL.md` | the instructions Claude follows |
| `scripts/` | the tools: open the debug port, find and load chats, download media, transcribe, preview, send |
| `references/internals.md` | the WhatsApp Desktop internals the scripts rely on |
| `notes.example.md`, `people.example.md` | templates for your private notes |

## Disclaimer

This is a personal project. It isn't affiliated with or endorsed by WhatsApp or Meta, and it relies on undocumented internals that can change at any time. Automating a WhatsApp account may go against WhatsApp's Terms of Service. Use it only on your own account, for your own conversations. It is built for that: by default every message waits for your approval, auto mode is something you switch on yourself, and sends are 3 to 7 seconds apart. You are responsible for what goes out in your name.

## License

[MIT](LICENSE)
