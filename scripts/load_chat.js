// Load message history for one or more chats into a dump (for fmt_chat.py, media.py, send.py).
// Run through cdp.py with --out <dump.json>.  Read-only: does not open the chat or mark it read.
// ARG: {chat: id | [ids], max?: number, since?: date, minMine?: number, trim?: bool,
//       styleN?: 10, ctxN?: 3, rounds?: number}
//   Loads older messages until `max` messages are in hand (default 2000, 400 with trim), or until it
//   is past `since` and holds `minMine` (default styleN) of the user's own texts from before it, or
//   the chat's start. `rounds` caps the loading calls per chat (default 400, 6 with trim).
//   trim (needs since): keep messages since `since` plus the user's last `styleN` texts and the other
//   side's last `ctxN` messages from before it - enough to copy the user's style in event batches.
// Dates: 'YYYY-MM-DD', 'YYYY-MM-DDTHH:MM' (PC local time) or epoch seconds.
// Media messages stay pinned in window.__wa_pins so media.py can still download them later.
const C = window.require('WAWebCollections');
const L = window.require('WAWebChatLoadMessages');
const A = ARG || {};
if (!A.chat) throw new Error('ARG.chat is required');
const toEpoch = v => {
  if (v == null || v === '') return null;
  if (typeof v === 'number') return v;
  const t = Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(v) ? v + 'T00:00' : v);
  if (isNaN(t)) throw new Error('bad date: ' + v);
  return Math.floor(t / 1000);
};
const since = toEpoch(A.since);
const max = A.max || (A.trim ? 400 : 2000);
const styleN = A.styleN != null ? A.styleN : 10;
const ctxN = A.ctxN != null ? A.ctxN : 3;
const minMine = A.minMine != null ? A.minMine : (since ? styleN : 0);
const rounds = A.rounds || (A.trim ? 6 : 400);
const SKIP = new Set(['e2e_notification', 'notification_template', 'protocol', 'gp2', 'ciphertext', 'notification']);
const MEDIA = new Set(['ptt', 'audio', 'image', 'video', 'ptv', 'document', 'sticker']);
window.__wa_pins = window.__wa_pins || new Map();

const textOf = m => String((m.type === 'chat' ? m.body : m.caption) || '');
const quoted = m => {
  try {
    const q = m.quotedMsg;
    if (!q) return null;
    const remote = m.quotedRemoteJid ? m.quotedRemoteJid.toString() : '';
    const s = (q.type === 'chat' ? q.body : q.caption) || `[${q.type}${q.filename ? ' ' + q.filename : ''}]`;
    return (remote === 'status@broadcast' ? 'STATUS: ' : '') + String(s).replace(/\s+/g, ' ').slice(0, 200);
  } catch (e) { return null; }
};
const sender = m => {
  try {
    const w = m.author;
    if (!w) return null;
    const k = C.Contact.get(w);
    return (k && (k.name || k.pushname)) || (w.user ? '+' + w.user : w.toString());
  } catch (e) { return null; }
};

const chats = [];
for (const id of [].concat(A.chat)) {
  const chat = C.Chat.get(id);
  if (!chat) { chats.push({id, err: 'chat not found'}); continue; }
  const isGroup = chat.id.server === 'g.us';
  const store = new Map();
  const keep = m => {
    const mid = m.id.toString();
    if (store.has(mid) || SKIP.has(m.type)) return;
    if (MEDIA.has(m.type)) window.__wa_pins.set(mid, m);
    const v = {id: mid, t: m.t || 0, me: !!m.id.fromMe, type: m.type, text: textOf(m).slice(0, 4000)};
    if (isGroup && !v.me) v.from = sender(m);
    if (m.duration) v.dur = Number(m.duration);
    if (m.filename) v.file = m.filename;
    if (m.mimetype) v.mime = m.mimetype;
    if (m.size) v.size = m.size;
    const q = quoted(m);
    if (q) v.q = q;
    if (m.isForwarded) v.fwd = true;
    store.set(mid, v);
  };
  const oldest = () => { let o = Infinity; for (const v of store.values()) if (v.t < o) o = v.t; return o; };
  const mineBefore = () => {
    let n = 0;
    for (const v of store.values()) if (v.me && v.type === 'chat' && (!since || v.t < since)) n++;
    return n;
  };
  chat.msgs.getModelsArray().forEach(keep);
  let reachedStart = false, loadErr = null;
  for (let r = 0; r < rounds; r++) {
    if (store.size >= max) break;
    if (since && oldest() < since && mineBefore() >= minMine) break;
    let got;
    try { got = await L.loadEarlierMsgs({chat}); } catch (e) { loadErr = String(e).slice(0, 200); break; }
    chat.msgs.getModelsArray().forEach(keep);
    if (!got || !got.length) { reachedStart = true; break; }
  }
  let msgs = [...store.values()].sort((a, b) => a.t - b.t);
  const newest_t = msgs.reduce((x, v) => Math.max(x, v.t), 0);
  const loaded = msgs.length;
  if (A.trim && since) {
    const before = msgs.filter(v => v.t < since);
    const keepIds = new Set([
      ...before.filter(v => v.me && v.type === 'chat').slice(-styleN),
      ...before.filter(v => !v.me).slice(-ctxN),
    ].map(v => v.id));
    msgs = msgs.filter(v => v.t >= since || keepIds.has(v.id));
  }
  const entry = {id: chat.id.toString(), name: chat.name || chat.formattedTitle || '', kind: isGroup ? 'group' : 'person',
                 unread: chat.unreadCount || 0, chat_t: chat.t || 0, newest_t, loaded, reachedStart, msgs};
  if (loadErr) entry.loadErr = loadErr;
  chats.push(entry);
}
return {loaded_at: Math.floor(Date.now() / 1000), since, chats};
