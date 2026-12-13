# whatsapp-impersonate: notes

Copy this file to `notes.md` (git ignores it). The skill reads it at the start of every run, so keep it short. Facts about individual people go in `people.md`.

## The user
- WhatsApp name: <your name as WhatsApp shows it>. Friends call them «…».
- Writes: <language and dialect, e.g. Egyptian Arabic>. English or Franco only with: <who>.
- Anything here overrides the style rules in SKILL.md.

## The user's voice
For voice replies. Leave it out if you don't use them.
- ElevenLabs voice id: `<from creative_list_voices>`. Model: `eleven_v4`.
- How they talk: <pitch and pace, words they say but never type, what made an earlier take sound wrong>.

## Mode
- Default: approve. Change it to auto to let Claude send on its own everywhere except private chats.
- Auto in: «<chat or group name>», «<…>».

## Private chats
Never part of batch work; open only when the user names the chat.
- «<chat name>»: partner.
- «<chat name>»: family group.

## Corrections (dated, newest last)
Each line: the date, the user's own words, and the rule they mean.
- YYYY-MM-DD: «<what the user said>». <the rule, in one line>.

## Frequent contacts and groups
- <name> («<nickname>»): who they are, how the user writes to them (length, emojis, words they use). (YYYY-MM-DD)
- Group «<name>»: who's in it, the tone there, and how the user posts. Replies there need `"group_ok": true`. (YYYY-MM-DD)
