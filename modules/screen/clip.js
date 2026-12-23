'use strict';
// Second part of the companion script (clip.md): Ctrl+C, Ctrl+X and Ctrl+V of this page go through the clipboard of the desk
// and the one of the PC displayed. Installed in desk-still.js after still.js (still_install.py). It does nothing until the
// desk says that the helper of this PC answers; the text copied on the PC goes to the desk, never through this page.
(() => {
  const given = document.currentScript?.dataset.desk || '';
  let desk = '';
  try {
    const u = new URL(given);
    if (u.origin === given && (u.protocol === 'https:' || (u.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(u.hostname)))) desk = given;
  } catch (e) { /* said by still.js */ }
  if (!desk || window.parent === window) return;

  const ARM_MS = 1000, COPY_MS = 4000, PASTE_MS = 5000, DATA_MS = 150; // longest waits: key held before a copy, new copy, text set, paste event
  const post = (data) => window.parent.postMessage(data, desk);
  let on = false, busy = false, epoch = 0; // epoch: +1 when the focus leaves, what was waiting is dropped
  let held = null, awaited = null, copying = null; // copy key held; paste event to come; copy under way (promise of its state)
  const queue = [], asks = new Map();

  function ask(op, ms, text) {
    return new Promise((done) => {
      const requestId = crypto.randomUUID(), end = (state) => { clearTimeout(tm); asks.delete(requestId); done(state); };
      const tm = setTimeout(() => end('fail'), ms);
      asks.set(requestId, end);
      post({ type: 'DESK_CLIP_ASK', requestId, op, text });
    });
  }
  const field = (el) => !!el?.closest?.('input, textarea, select') || !!el?.isContentEditable; // text fields of the page itself
  const opOf = (e) => (on && e.type === 'keydown' && e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey ? { c: 'copy', x: 'copy', v: 'paste' }[e.key.toLowerCase()] : undefined);
  function again({ e, target }) { // the page of the tool gets the key it was not given
    const { type, key, code, location, repeat, keyCode, which, ctrlKey, shiftKey, altKey, metaKey } = e;
    (target?.isConnected ? target : document.body).dispatchEvent(new KeyboardEvent(type, { key, code, location, repeat, keyCode, which, ctrlKey, shiftKey, altKey, metaKey, bubbles: true, cancelable: true, composed: true }));
  }

  // Keys typed while one waits are kept and given after it, in order: Ctrl released early, Enter right after Ctrl+V...
  function key(e) {
    if (!e.isTrusted || (!on && !busy) || field(e.target)) return;
    const op = opOf(e);
    if (!busy && !op) return;
    e.stopImmediatePropagation();
    const item = { e, target: e.target, op };
    if (op !== 'paste' || e.repeat) e.preventDefault(); // Ctrl+V: the browser answers with a paste event, which gives the text without any permission
    if (op && e.repeat) return;
    if (op === 'paste') item.data = new Promise((done) => { awaited = done; setTimeout(() => done(null), DATA_MS); });
    queue.push(item);
    if (!busy) pump();
  }
  async function pump() {
    const mine = epoch;
    busy = true;
    while (queue.length) {
      const item = queue.shift();
      if (item.op === 'copy') await copy(item); else if (item.op === 'paste') await paste(item, mine); else again(item);
      if (mine !== epoch) return;
    }
    busy = false;
  }
  async function copy(item) {
    held = item;
    const state = await ask('arm', ARM_MS); // the PC notes the state of its clipboard before the key
    if (held === item) { held = null; again(item); }
    if (state !== 'ok') { post({ type: 'DESK_CLIP_MISSED' }); return; }
    const mine = copying = ask('copy', COPY_MS);
    mine.then(() => { if (copying === mine) copying = null; });
  }
  async function paste(item, mine) {
    const data = await item.data, before = copying && await copying;
    if (mine !== epoch) return;
    if (before && before !== 'none' && before !== 'fail') { again(item); return; } // just copied on the PC: it is what is pasted
    if (!data?.text) { if (data?.other) post({ type: 'DESK_CLIP_OTHER' }); again(item); return; }
    const state = await ask('paste', PASTE_MS, data.text);
    if (mine === epoch && ['set', 'same', 'kept'].includes(state)) again(item); // else nothing is pasted: it would be an older copy
  }

  addEventListener('keydown', key, true);
  addEventListener('keyup', key, true);
  addEventListener('paste', (e) => {
    if (!awaited || !e.isTrusted) return; // Ctrl+Shift+V: left to the tool
    e.stopImmediatePropagation(); e.preventDefault();
    awaited({ text: e.clipboardData?.getData('text/plain') || '', other: !!e.clipboardData?.files.length });
    awaited = null;
  }, true);
  addEventListener('blur', () => { // before the tool releases its keys
    epoch++; busy = false; queue.length = 0; awaited = null;
    if (held) { const item = held; held = null; again(item); }
  });
  addEventListener('focus', () => { if (on) post({ type: 'DESK_CLIP_FOCUS' }); });
  addEventListener('message', (e) => {
    if (e.source !== window.parent || e.origin !== desk) return;
    const type = e.data?.type;
    if (type === 'DESK_CLIP_ON') on = true;
    else if (type === 'DESK_CLIP_OFF') { on = false; for (const end of [...asks.values()]) end('fail'); }
    else if (type === 'DESK_CLIP_ANSWER') asks.get(e.data.requestId)?.(String(e.data.state));
  });
  post({ type: 'DESK_CLIP_READY' });
})();
