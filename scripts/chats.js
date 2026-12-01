// List chats by name and/or recent activity.  Run through cdp.py.
// ARG: {query?: string | string[], member?: string | string[], since?: date, groups?: bool, limit?: number}
//   query   match on the saved name / WhatsApp name; Arabic letters normalised (أ=ا، ى=ي، ة=ه),
//           every word of the query must appear. Give Arabic and Latin spellings as two queries.
//   member  also list the groups that have a participant with that name (`member` in the result says
//           who matched). For people who talk to the user mostly inside a group: a client, partners,
//           a family group. Their 1:1 chat can be nearly empty while the real talk is in the group.
//   since   only chats active since then: 'YYYY-MM-DD', 'YYYY-MM-DDTHH:MM' (PC local time) or epoch seconds
//   groups  include groups when listing by `since` (a name query always looks at groups too)
const C = window.require('WAWebCollections');
const A = ARG || {};
const norm = s => String(s || '').toLowerCase()
  .replace(/[ً-ٰٟـ]/g, '')
  .replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').replace(/ؤ/g, 'و').replace(/ئ/g, 'ي')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
const toEpoch = v => {
  if (v == null || v === '') return null;
  if (typeof v === 'number') return v;
  const t = Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(v) ? v + 'T00:00' : v);
  if (isNaN(t)) throw new Error('bad date: ' + v);
  return Math.floor(t / 1000);
};
const since = toEpoch(A.since);
const queries = [].concat(A.query || []).map(norm).filter(Boolean);
const members = [].concat(A.member || []).map(norm).filter(Boolean);
const matches = (q, n) => n === q || n.startsWith(q) || q.split(' ').every(w => n.includes(w));
// Names of a group's participants, as this PC knows them (saved name, WhatsApp name).
const participants = c => {
  try {
    const gm = c.groupMetadata || (C.GroupMetadata && C.GroupMetadata.get(c.id));
    const ps = gm && gm.participants;
    const arr = ps ? (ps.getModelsArray ? ps.getModelsArray() : (ps._models || [])) : [];
    return arr.map(p => {
      const k = C.Contact.get(p.id) || p.contact || {};
      return [...new Set([k.name, k.pushname, k.verifiedName, k.formattedName].filter(Boolean))];
    }).filter(ns => ns.length);
  } catch (e) { return []; }
};
const SYS = new Set(['e2e_notification', 'notification_template', 'protocol', 'gp2', 'ciphertext']);
const when = t => t ? new Date(t * 1000).toLocaleString('en-GB',
  {day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit'}) : '';
const kind = c => ({'g.us': 'group', 'broadcast': 'broadcast', 'newsletter': 'channel'})[c.id.server] || 'person';
const names = c => {
  const k = c.contact || {};
  return [...new Set([c.name, c.formattedTitle, k.name, k.pushname, k.verifiedName].filter(Boolean))];
};
const last = c => {
  try {
    const a = c.msgs.getModelsArray();
    for (let i = a.length - 1; i >= 0; i--) {
      const m = a[i];
      if (SYS.has(m.type)) continue;
      const s = m.type === 'chat' ? m.body : `[${m.type}]` + (m.caption ? ' ' + m.caption : '');
      return (m.id.fromMe ? 'ME: ' : '') + String(s || '').replace(/\s+/g, ' ').slice(0, 100);
    }
  } catch (e) {}
  return '';
};
const out = [];
const searching = queries.length || members.length;
for (const c of C.Chat.getModelsArray()) {
  const k = kind(c);
  if (k === 'broadcast' || k === 'channel') continue;
  if (k === 'group' && !searching && !A.groups) continue;
  if (since && (c.t || 0) < since) continue;
  let score = searching ? 0 : 1, member = null;
  if (queries.length) {
    const ns = names(c).map(norm);
    for (const q of queries) {
      const words = q.split(' ');
      for (const n of ns) {
        if (n === q) score = Math.max(score, 3);
        else if (n.startsWith(q)) score = Math.max(score, 2);
        else if (words.every(w => n.includes(w))) score = Math.max(score, 1);
      }
    }
  }
  if (members.length && k === 'group') {
    for (const ns of participants(c)) {
      if (ns.some(n => members.some(q => matches(q, norm(n))))) { member = ns.join(' / '); break; }
    }
    if (member) score = Math.max(score, 1);
  }
  if (!score) continue;
  const ns = names(c);
  const row = {id: c.id.toString(), name: ns[0] || '', also: ns.slice(1).join(' / '), kind: k,
               unread: c.unreadCount || 0, archived: !!c.archive, t: c.t || 0, when: when(c.t), last: last(c), score};
  if (member) row.member = member;
  out.push(row);
}
out.sort((a, b) => b.score - a.score || b.t - a.t);
return {count: out.length, chats: out.slice(0, A.limit || (searching ? 15 : 1000))};
