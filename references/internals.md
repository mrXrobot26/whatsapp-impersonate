# WhatsApp Desktop internals the scripts rely on

These were checked on WhatsApp Desktop 2.2645 (Microsoft Store, Windows 11) in November 2026. WhatsApp ships new JS every few weeks. When something here stops working, find the new name with `grep_src.py` and update both the script and this file.

## Getting in
- **Package.** `5319275A.WhatsAppDesktop` (family `5319275A.WhatsAppDesktop_cv1g1gvanyjgm`, app id `App`), exe `WhatsApp.Root.exe`. The UI is a WebView2 that shows `https://web.whatsapp.com`.
- **Debug port.** WebView2 reads `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`, and the variable has to be set inside the package's context. That is why restart_whatsapp.ps1 uses `Invoke-CommandInDesktopPackage … cmd.exe /c set …=--remote-debugging-port=9333&& start "" WhatsApp.Root.exe`.
- **Security.** While the port is open, any local process can control the account. Close it by restarting normally as soon as you're done.
- **Driving it.** Use `Runtime.evaluate` (`awaitPromise`, `returnByValue`) on the page target. `window.require('<module>')` returns WhatsApp's internal modules.
  - For a name that doesn't exist, it returns `{}` and throws nothing. modules.js reports that as MISSING.
- **Reading the code.** Every bundle line is one module, `__d("<Name>",[deps],function(…){…},98);`, and minified function names change with every build.
  - Search for `__d("<Name>"` or a string literal. `grep_src.py --module <Name> --out <file>` saves the whole module.
  - A function's real signature is in its module, e.g. `a.sendToChat=function(t){var e=t.chat,…`.
- **Screenshots.** `Page.captureScreenshot` hangs while the window is minimised.

## Modules and calls
| need | call |
|---|---|
| collections | `require('WAWebCollections')`, which has `.Chat`, `.Msg` and `.Contact`, each with `.get(idString)` and `.getModelsArray()` |
| older messages | `require('WAWebChatLoadMessages').loadEarlierMsgs({chat})` takes an object argument. It returns the messages it loaded, or an empty result at the start of the chat |
| send text | `require('WAWebSendTextMsgChatAction').sendTextMsgToChat(chat, text, {quotedMsg})`. `quotedMsg` is the Msg model; the function calls `quotedMsg.msgContextInfo(chat.id)` |
| send a picture | `const od = await require('WAWebMediaOpaqueData').createFromData(file, file.type)` (a `File`), then `const prep = require('WAWebPrepRawMedia').prepRawMedia(od, {})`, `await prep.waitForPrep()`, `await prep.sendToChat({chat, options: {caption, quotedMsg}})`. `sendToChat` takes ONE object since 2.3000.1056 (older code passed `(chat, opts)`). It uploads, sends, and resolves to `{messageSendResult: 'OK', msg}`. A PNG goes out as a JPEG with the long side at most 1600 px. Checked 2026-11-29 on 2.3000.1056505293; modules unchanged on 2.3000.1056508271 the same day |
| send a voice note | the picture path with a `File` of type `audio/ogg; codecs=opus` and `prepRawMedia(od, {isPtt: true})`. The data from `waitForPrep()` must have `type: 'ptt'`; when it has no `waveform`, send.py sets one (`Uint8Array` of 64 values, 0-100). Checked 2026-12-13 on 2.3000.1058830643: a 3 s note to the user's own chat arrived as `ptt` with the length and the 64 bars |
| the user's own chat ("message yourself") | its id is the user's own lid: `require('WAWebUserPrefsMeUser').getMaybeMeLidUser()`. `contact.isMe` isn't set on it. Every message there is `fromMe`. Checked 2026-12-13 |
| mention in a group | the body holds `@<member id user part>` (e.g. `@123456789012345`) and the options of `sendTextMsgToChat` carry `mentionedJidList: [member wid]`; it reads `mentionedJidList` and `groupMentions` from its options. The sent Msg has `mentionedJidList`, which send.py checks. Checked 2026-11-30 |
| group members | `chat.groupMetadata.participants.getModelsArray()` gives participant models; `p.id` is the wid, and `Collections.Contact.get(p.id)` has `name` (saved) and `pushname`. Loaded for every group in the chat list, without opening it. Checked 2026-11-29 |
| mark read | `require('WAWebUpdateUnreadChatAction').sendSeen({chat, threadId, afterAvailable: false})` |
| media bytes | `require('WAWebDownloadManager').downloadManager.downloadAndMaybeDecrypt({downloadQpl: require('WAWebStartMediaDownloadQpl').startMediaDownloadQpl({entryPoint: 'MediaDownload'}), directPath, encFilehash, filehash, mediaKey, mediaKeyTimestamp, type, mimetype, signal})`. It returns an ArrayBuffer |
| expired media | `await msg.downloadMedia({downloadEvenIfExpensive: true, rmrReason: 1})` asks the sender's phone to upload the file again; then download it again |

## Ids and fields
- **Chat ids.** Most people are `…@lid` now, some are `…@c.us`. Groups are `…@g.us`, statuses are `status@broadcast`, channels are `…@newsletter`. Get the string with `chat.id.toString()`.
- **Message ids.** `m.id.toString()` is `<fromMe>_<chat>_<stanza>`, and `m.id.id` is the stanza id. A reply's `quotedStanzaID` equals the quoted message's `m.id.id`.
- **`m.t`** is the time in epoch seconds.
- **`m.type`** is one of: chat, ptt (voice note), audio, image, video, ptv (round video), document, sticker, revoked, location, vcard, poll_creation, call_log. The system types e2e_notification, notification_template, protocol, gp2 and ciphertext are skipped.
- **Text.** `m.body` holds the text of a chat message, `m.caption` the caption of media.
- **Quotes.** `m.quotedMsg` is the quoted message. `m.quotedRemoteJid` set to `status@broadcast` means the message replies to a status.
- **`m.ack`:** 0 pending, 1 sent, 2 delivered, 3 read, 4 played.
- **Chat fields.** `chat.t` is the last activity; `chat.unreadCount` is the unread count.

## Gotchas
- Loaded messages get unloaded again. Keep plain copies, as load_chat.js does, and pin any models you still need (`window.__wa_pins`).
- The newest message is the one with the highest `m.t`, not the last array item, because a notification can sit after it.
- When `chat.t` is newer than every loaded message, the newest messages aren't loaded. Don't trust a "nothing new" check then.
- After a restart the chat list fills in over several seconds. cdp.py waits for it.
- To check what came in since a dump, compare `m.t` with the dump's `newest_t`.
- Several replies to one chat: the first send is itself "a message from the user after the dump". send.py passes the ids it already sent as `own_ids` and leaves them out of `mineAfter`.
  - Before 2026-11-29 the second and later replies came back `you_replied` and were skipped.
  - The ids come from every `*.sent.json` beside the replies file, so a second replies file against an older dump works too.

## Transcription
- **Model.** faster-whisper `mobiuslabsgmbh/faster-whisper-large-v3-turbo`, CPU int8, `local_files_only=True`. Download it once (about 1.6 GB, see the README), and only with the user's OK; after that it loads offline.
- **Language.** Forcing `language="ar"` turns English recordings into nonsense. transcribe.py detects the language per note, and redoes a note as Arabic when detection lands on some other language.
- **Accuracy.** Egyptian Arabic comes out readable but not exact. Names and English tech words get mangled, so read with care.
- **Speed.** About the length of the audio on a laptop CPU: on 2026-11-29 four notes, about 2.5 minutes of audio in all, took about 3 minutes. That's why transcribe.py goes newest first and takes `--only`.
