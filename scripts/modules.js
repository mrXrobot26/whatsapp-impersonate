// What WhatsApp's internal modules export right now, and the WhatsApp version.  Run through cdp.py.
// ARG: [module names], e.g. ["WAWebPrepRawMedia", "WAWebSendTextMsgChatAction"]
// For each module: its exports, with `fn/N` for a function taking N declared arguments, or the error
// when the module no longer exists. The first check when a script call starts failing after an update:
// a missing module or a changed argument count tells you what to look up with grep_src.py --module.
const out = {version: (window.Debug && window.Debug.VERSION) || null};
for (const name of [].concat(ARG || [])) {
  try {
    const m = window.require(name);
    const keys = Object.keys(m || {});
    if (!keys.length && typeof m !== 'function') {  // require() hands back {} for a module that doesn't exist
      out[name] = 'MISSING (no exports): renamed or removed; look for it with grep_src.py';
      continue;
    }
    const desc = {};
    for (const k of keys.slice(0, 60)) {
      const v = m[k];
      desc[k] = typeof v === 'function' ? 'fn/' + v.length : typeof v;
    }
    out[name] = desc;
  } catch (e) {
    out[name] = 'ERROR ' + String(e).slice(0, 120);
  }
}
return out;
