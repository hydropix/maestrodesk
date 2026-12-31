'use strict';
/* MaestroDesk: message field of the conversation (sending, text given back after a failure, attachments, help text, height).
   Loaded after desk-dom.js and desk-media.js, before app.js, whose names it uses at the call only; app.js calls
   composerInit() to add the listeners. */

// ---------- envoyer ----------
const pending = []; // sent messages not yet seen in the transcript: {text, at, known (ids already there), ok, okAt}
// Accepted but never seen, while Maestro has replied since: after 3 min, no longer greyed
// ("sent (unconfirmed)"); forgotten after 30 min
const PENDING_UNSURE = 180000;
// Comparison ignoring whitespace (the server already strips paste tags from long messages)
const norm = (t) => t.replace(/\s+/g, ' ').trim();
async function post(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || i18n.t('ui.erreur_http_d', r.status)); e.status = r.status; e.sent = d.sent; e.data = d; throw e; }
  return d;
}
// Send without a clear response (desk restarted during sending, proxy error, 503 "not taken"
// while the message arrives late): ask the server whether it reached the transcript,
// every 2 s for 40 s. Seen → sent (the text never returns to the field).
const SEND_CHECK_MS = 40000;
async function sentAfterAll(p) {
  const end = Date.now() + SEND_CHECK_MS;
  while (Date.now() < end) {
    await new Promise((res) => setTimeout(res, 2000));
    if (p.seen) return true; // already seen in the conversation
    try { if ((await post('/api/send/check', { text: p.text, age: (Date.now() - p.at) / 1000 })).seen) return true; } catch (e) { /* desk not back yet */ }
  }
  return false;
}
// withPieces: attach the pieces from the input field, sent first to the homelab then cited
// by their path after the text, one "[pièce jointe : …]" line each (Maestro reads them)
// Result: true = message sent (the field stays empty); false = not sent (error message shown,
// the caller gives the text back to the field with giveBack)
// fixes: replacements from the corrections list made by dictation ([{de, vers}], see dictFixes), and {said} per reviewed dictation;
// the desk cites to Maestro those still visible in the text, hidden from the Director
// withPieces: true = the console's pieces; an input element = the pieces pasted into that dictation field (fieldPieces)
// external: parts of the text the user did not write (option label, ticket title, quote), in order, exactly as in the
// text: the desk server frames them for the Producer (dispatch/guard.py mark), the message shown stays the same
// kept: the caller keeps the text where it was typed or chosen (answer card, "To do", suggestion): the failure message
// does not say that it went back to the input box
// answer: answer to a decision card, handed to the Producer once its turn is over, one at a time (docs/answer-queue.md)
// answer: cards answered by this text, [[key, dsig, time of the free answer already given]] (refused if one was answered elsewhere
// meanwhile), or { explain: {key, q} }: explanation asked on a card, no answer (docs/decision-explain.md)
async function send(text, withPieces, fixes, external, kept, answer) {
  text = text.trim();
  const fid = withPieces instanceof Element ? withPieces.id : '', fld = fid ? () => { const i = fpEl(fid); if (i) fpRender(i); } : null;
  const list = fid ? fpList(fid).slice() : withPieces === true ? pieces.slice() : [];
  if (!text && !list.length) return false;
  if (sending) { toast(kept ? i18n.t('ui.envoi_deja_en_cours') : i18n.t('ui.envoi_deja_en_cours_texte_remis')); return false; }
  sending = true;
  try {
    if (list.length) {
      try { for (const p of list) if (!p.up) await uploadPiece(p, fld || renderPieces); } catch (e) { toast(i18n.t('ui.piece_jointe_non_envoyee_d', e.message)); return false; }
      text = [text, ...list.map((p) => i18n.marker('attachment', p.up.path))].filter(Boolean).join('\n');
    }
    const p = { text, at: Date.now(), known: new Set(D ? D.chat.map((it) => it.id) : []), ok: false };
    pending.push(p); renderChat(true);
    try { await post('/api/send', { text, ...(fixes?.length ? { fixes } : {}), ...(external?.length ? { external } : {}), ...(answer?.explain ? answer : answer ? { answer: true, cards: answer.filter(([, sig]) => sig).map(([key, sig, at]) => ({ key, sig, ...(at ? { at } : {}) })) } : {}) }); } catch (e) {
      // Safe failure (refused, Maestro stopped, desk restarting): nothing was sent. Otherwise: verify
      let arrived = false;
      if (e.sent !== false) { p.checking = true; renderChat(true); arrived = await sentAfterAll(p); }
      if (!arrived) {
        if (pending.includes(p)) pending.splice(pending.indexOf(p), 1);
        renderChat(true);
        const why = e.status ? e.message : i18n.t('ui.bureau_injoignable_d');
        toast(kept ? i18n.t('ui.message_non_envoye_raison', why) : i18n.t('ui.message_non_envoye_d', why, isPhone() ? i18n.t('ui.texte_garde_dans_la_relecture') : i18n.t('ui.texte_remis_dans_la_zone_de')));
        return false;
      }
    }
    p.ok = true; p.okAt = Date.now(); p.checking = false; renderChat(true);
    if (fid) fpDrop(fid, list); else list.forEach(dropPiece);
    return true;
  } finally { sending = false; renderPieces(); fld?.(); }
}
// Send failure: the text returns to the field, before anything the Director may have retyped in the meantime
let backExt = []; // external parts of a text given back: sent with it again, unless edited (the server skips what it does not find)
function giveBack(text, external) {
  if (external) backExt = external;
  const cur = msgEl.value.trim();
  msgEl.value = cur && cur !== text.trim() ? text.trim() + '\n' + cur : text;
  autosize();
}

// ---------- attachments: Ctrl+V, drag and drop, paperclip ----------
const PIECE_MAX = 20 * 1024 * 1024, PIECES_MAX = 10;
const PIECE_EXT = new Set(['png', 'jpg', 'jpeg', 'jpe', 'gif', 'webp', 'bmp', 'pdf', 'html', 'css', 'java', 'go', ...MD_EXT, ...TEXT_EXT]);
const MIME_EXT = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/gif': 'gif', 'image/webp': 'webp', 'image/bmp': 'bmp', 'application/pdf': 'pdf', 'text/plain': 'txt' };
const pieces = []; // {id, file, name, ext, url (local preview), up (server response once sent), busy}
let sending = false, pieceSeq = 0;
const pjEl = $('#pj'), pjFile = $('#pj-file');
const sizeTxt = (n) => (n < 1024 ? i18n.t('ui.taille_o_d', n) : n < 1048576 ? i18n.t('ui.taille_ko_d', Math.round(n / 1024)) : i18n.t('ui.taille_mo_d', (n / 1048576).toLocaleString(i18n.locale, { minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false })));
// Pieces of a list (console: pieces; free discussion: tw.pieces): name, type, size checked before sending
function piecesAdd(list, fileList) {
  for (const file of fileList) {
    if (list.length >= PIECES_MAX) { toast(i18n.t('ui.pieces_jointes_au_plus_par_message', PIECES_MAX)); break; }
    const ext = (/\.([^.]+)$/.exec(file.name || '') || [])[1]?.toLowerCase() || MIME_EXT[file.type] || '';
    const name = /\.[^.]+$/.test(file.name || '') && !/^image\.\w+$/.test(file.name) ? file.name : (file.type.startsWith('image/') ? 'capture' : 'fichier') + (ext ? '.' + ext : '');
    if (!PIECE_EXT.has(ext)) { toast(i18n.t('ui.type_refuse_images_pdf_texte_ou', name)); continue; }
    if (file.size > PIECE_MAX) { toast(i18n.t('ui.piece_trop_grosse_d', name, sizeTxt(file.size))); continue; }
    if (!file.size) { toast(i18n.t('ui.fichier_vide', name)); continue; }
    list.push({ id: ++pieceSeq, file, name, ext, url: file.type.startsWith('image/') ? URL.createObjectURL(file) : '' });
  }
}
function addPieces(fileList) { piecesAdd(pieces, fileList); renderPieces(); }
function dropPiece(p) {
  const i = pieces.indexOf(p); if (i < 0) return;
  pieces.splice(i, 1);
  if (p.url) URL.revokeObjectURL(p.url);
}
function renderPieces() {
  setTimeout(renderSugg); // an attachment hides the suggestion
  pjEl.hidden = !pieces.length;
  pjEl.innerHTML = pjHtml(pieces, 'data-pj', sending);
}
// Send a piece to the homelab (POST /api/upload) → p.up = {rel, path, ...}; render: redraw of its strip
async function uploadPiece(p, render = renderPieces) {
  p.busy = true; render();
  try {
    const r = await fetch('/api/upload', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1', 'X-Filename': encodeURIComponent(p.name) }, body: p.file });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(`${p.name} : ${d.error || i18n.t('ui.erreur_http_d', r.status)}`);
    p.up = d;
  } finally { p.busy = false; render(); }
}
// Ctrl+V of an image or files; if there is also text (spreadsheet, word processor), the text is what gets pasted
// (clipFiles: null when the paste is text or holds no file; then the browser pastes as usual)
function clipFiles(e) {
  const cd = e.clipboardData; if (!cd || cd.types.includes('text/plain')) return null;
  const fl = [...cd.files];
  if (!fl.length) for (const it of cd.items || []) if (it.kind === 'file') { const f = it.getAsFile(); if (f) fl.push(f); }
  return fl.length ? fl : null;
}
// Strip of thumbnails of a piece list (console, discussion, dictation field): attr = data attribute of the × button
const pjHtml = (list, attr, off) => list.map((p) => `<div class="pj-it${p.busy ? ' busy' : ''}" title="${esc(p.name)}">` +
  (p.url ? `<img alt="" src="${p.url}">` : `<span class="att-ico">${esc(p.ext.slice(0, 4).toUpperCase())}</span>`) +
  `<span class="pj-t"><span class="att-name">${esc(p.name)}</span><span class="pj-s">${p.busy ? i18n.t('ui.envoi_2') : p.up ? i18n.t('ui.envoyee') : sizeTxt(p.file.size)}</span></span>` +
  `<button type="button" class="pj-x" ${attr}="${p.id}" aria-label="${i18n.t('ui.retirer', esc(p.name))}" title="${i18n.t('ui.retirer_2')}"${off ? ' disabled' : ''}>×</button></div>`).join('');
// Ctrl+V of an image in a [data-dict] field whose kind takes pieces (DICT_KINDS[k].pieces; docs/architecture.md):
// same pieces as the console (piecesAdd, uploadPiece, one attachment line each, sent by send(text, input)), kept
// per field id across re-renders of the card (fieldPieces), strip .fld-pj under the field. A field with its own
// paste handler (discussion, module) has already called preventDefault: left alone.
const fieldPieces = new Map(); // input id → pieces
let fieldSeq = 0;
const fpList = (id) => fieldPieces.get(id) || [];
function fpRender(inp) {
  const list = fpList(inp.id), wrap = inp.closest('[data-dict]'); if (!wrap) return;
  let box = wrap.nextElementSibling?.classList.contains('fld-pj') ? wrap.nextElementSibling : null;
  if (!box && !list.length) return;
  if (!box) { box = Object.assign(document.createElement('div'), { className: 'pj fld-pj' }); wrap.after(box); }
  box.hidden = !list.length; box.dataset.fpj = inp.id;
  box.innerHTML = pjHtml(list, 'data-fpj-x', sending);
}
// HTML of the strip at the render of a field (dictField): pieces pasted before a re-render stay in sight
function fpStrip(input) {
  const id = /\bid="([^"]+)"/.exec(input)?.[1], list = id ? fieldPieces.get(id) : null;
  return list?.length ? `<div class="pj fld-pj" data-fpj="${esc(id)}">${pjHtml(list, 'data-fpj-x', sending)}</div>` : '';
}
function fpDrop(id, list) {
  const all = fieldPieces.get(id); if (!all) return;
  for (const p of list) { const i = all.indexOf(p); if (i >= 0) { all.splice(i, 1); if (p.url) URL.revokeObjectURL(p.url); } }
  if (!all.length) fieldPieces.delete(id);
}
const fpEl = (id) => document.getElementById(id);
// Pieces of a field that goes to a worker (follow, meet, ctx): uploaded, then their "date/name" go in the request
// as `attachments`; the desk copies them to the PC (web/app.py worker_attachments). fpDrop(id, list) after success.
async function fpUp(inp) {
  const list = fpList(inp.id).slice();
  for (const p of list) if (!p.up) await uploadPiece(p, () => fpRender(inp));
  return { list, att: list.length ? { attachments: list.map((p) => p.up.rel) } : {} };
}
// Drag and drop onto the console; elsewhere, the browser would open the file in place of the desk
const conEl = $('#o-console');
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes(i18n.t('ui.files'));
const touchKb = matchMedia('(pointer: coarse)');
// Help text of input fields on one line: Chromium ignores text-overflow on
// ::placeholder (hard cut) → "…" set here at the field's usable width, redone on resize and once
// fonts are loaded; full text in data-ph
const phCtx = document.createElement('canvas').getContext('2d');
const phRO = new ResizeObserver((es) => es.forEach((e) => fitPh(e.target)));
function setPh(el, text) {
  if (!el) return;
  if (!el.dataset.ph) phRO.observe(el);
  // Same text and font as last time: nothing measured (called at every reading; resizes go through phRO)
  const k = text + (el.classList.contains('ghost') ? '' : '');
  if (el._phk === k) return;
  el._phk = k; el.dataset.ph = text; fitPh(el);
}
function fitPh(el) {
  const full = el.dataset.ph, s = getComputedStyle(el);
  const w = el.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - 2;
  if (!full || !el.clientWidth) return; // hidden: redone when the field takes its size
  phCtx.font = `${el.classList.contains('ghost') ? 'italic ' : ''}${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  let t = full;
  if (phCtx.measureText(full).width > w) {
    let lo = 0, hi = full.length;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (phCtx.measureText(full.slice(0, m).trimEnd() + '…').width <= w) lo = m; else hi = m - 1; }
    t = full.slice(0, lo).trimEnd() + '…';
    if (phCtx.measureText(t).width > w) t = ''; // not even "…"
  }
  if (el.placeholder !== t) el.placeholder = t;
}
function autosize(el = msgEl) { if (el.tagName !== 'TEXTAREA') return; el.style.height = 'auto'; el.style.height = Math.min(220, el.scrollHeight + 2) + 'px'; }
// Mobile keyboard: the map slides to keep the input field above the keyboard (visualViewport)
function keepComposerVisible() {
  const vv = window.visualViewport;
  if (!vv || document.activeElement !== msgEl || isPhone()) return; // phone: the console already follows the visible part
  const r = $('#composer').getBoundingClientRect(), top = vv.offsetTop + 8, bottom = vv.offsetTop + vv.height - 8;
  const dy = r.bottom > bottom ? Math.max(bottom - r.bottom, top - r.top) : r.top < top ? top - r.top : 0;
  const g = goal();
  if (Math.abs(dy) > 2) goView(g.x, g.y + dy, Math.exp(g.l));
}

function composerInit() {
  $('#composer').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (hearing && !hearing.heard) listenDrop(hearing); // nothing said: the text typed is sent as usual
    // During dictation: Send (button or Enter) stops the mic and sends the transcription without a pop-up
    // (opened without a click, listen: a voice nearby may have been taken for the answer, so it always goes through the review)
    if (rec && CX === consoleTarget) { audioCtx(); rec.direct = !rec.auto; rec.recorder.stop(); return; }
    if (dictDirect && CX === consoleTarget) return toast(i18n.t('ui.dictee_en_cours_de_transcription_elle'));
    const text = msgEl.value, wasDictated = dictPrefix, fixes = dictFixes;
    msgEl.value = ''; autosize();
    // Text from a dictation (even edited): prefixed on send, not in the field
    if (await send(text.trim() && wasDictated ? wasDictated + text.trim() : text, true, wasDictated ? fixes : [], backExt.filter((x) => text.includes(x)))) { dictPrefix = ''; dictFixes = []; backExt = []; }
    else if (text.trim()) { giveBack(text); dictPrefix = wasDictated; dictFixes = fixes; } // real failure only: nothing was sent
  });
  pjEl.addEventListener('click', (e) => {
    const x = e.target.closest('[data-pj]'); if (!x || sending) return;
    const p = pieces.find((q) => q.id === +x.dataset.pj);
    if (p) { dropPiece(p); renderPieces(); msgEl.focus(); }
  });
  $('#pj-add').onclick = () => pjFile.click();
  pjFile.addEventListener('change', () => { addPieces(pjFile.files); pjFile.value = ''; msgEl.focus(); });
  msgEl.addEventListener('paste', (e) => { const fl = clipFiles(e); if (fl) { e.preventDefault(); addPieces(fl); } });
  document.addEventListener('paste', (e) => {
    if (e.defaultPrevented) return;
    const inp = e.target.closest?.('[data-dict] input, [data-dict] textarea'); if (!inp) return;
    if (!DICT_KINDS[inp.closest('[data-dict]').dataset.dict]?.pieces) return;
    const fl = clipFiles(e); if (!fl) return;
    e.preventDefault();
    if (!inp.id) inp.id = 'fld-' + ++fieldSeq;
    const list = fieldPieces.get(inp.id) || [];
    piecesAdd(list, fl);
    if (list.length) fieldPieces.set(inp.id, list);
    fpRender(inp);
  });
  document.addEventListener('click', (e) => {
    const x = e.target.closest('[data-fpj-x]'); if (!x || sending) return;
    const id = x.closest('[data-fpj]')?.dataset.fpj, p = fpList(id).find((q) => q.id === +x.dataset.fpjX);
    if (!p) return;
    fpDrop(id, [p]);
    const inp = fpEl(id); if (inp) { fpRender(inp); inp.focus({ preventScroll: true }); }
  });
  for (const t of ['dragenter', 'dragover']) conEl.addEventListener(t, (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; conEl.classList.add('drop'); });
  conEl.addEventListener('dragleave', (e) => { if (!conEl.contains(e.relatedTarget)) conEl.classList.remove('drop'); });
  conEl.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); conEl.classList.remove('drop'); addPieces(e.dataTransfer.files); msgEl.focus(); });
  window.addEventListener('dragover', (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener('drop', (e) => { if (hasFiles(e)) e.preventDefault(); });
  // Phone: keyboard button = restores the text field (hidden by default), dictation tucks away
  $('#kb-btn').addEventListener('click', () => {
    const c = $('#composer'), on = c.classList.toggle('typing');
    $('#kb-btn').setAttribute('aria-pressed', on);
    if (on) { msgEl.focus(); msgEl.setSelectionRange(msgEl.value.length, msgEl.value.length); } else msgEl.blur();
  });
  msgEl.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(isPhone() && touchKb.matches)) { e.preventDefault(); $('#composer').requestSubmit(); } });
  document.fonts?.addEventListener?.('loadingdone', () => document.querySelectorAll('[data-ph]').forEach(fitPh)); // web font arrived: refit
  document.fonts?.ready.then(() => document.querySelectorAll('textarea[data-ph]').forEach(fitPh));
  msgEl.addEventListener('input', () => { autosize(); if (!msgEl.value.trim()) { dictPrefix = ''; dictFixes = []; } });
  window.visualViewport?.addEventListener('resize', keepComposerVisible);
  msgEl.addEventListener('focus', () => setTimeout(keepComposerVisible, 350));
  $('#stop').onclick = () => post('/api/interrupt').catch((e) => toast(i18n.t('ui.echec_d', e.message)));
}
