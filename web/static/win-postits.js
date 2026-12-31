'use strict';
/* MaestroDesk: post-its of the desk (one window per note, list of the notes). Loaded before app.js, whose names it uses at
   the call only; app.js calls piInit() to add the listeners. */

// ---------- Post-its (« pense-bêtes »): short Markdown notes of the Director or the Producer (docs/postits.md) ----------
// Server state /api/postits (web/postits.py: operations under a lock, `postits_rev` in /api/state); one window per note
// n:<id> (wins type 'note': {note, min}; place in the layout like any window), filed in a box like a card (header
// {k:'note', id, at}). New note: draft window nd:<…> in edit mode, created on the server at « Enregistrer » only (winRename).
// Edit: the `mt` the editor started from is sent; changed elsewhere → 409, text kept, a second « Enregistrer » overwrites.
// The body (Markdown, mdDoc) is inert: selectable, never drags, folds or closes the note; the note moves by its band.
const PI_PFX = 'n:', PI_DRAFT = 'nd:', PIS_ID = 'pis', PI_W = 440, PI_H = 320;
const pi = { srv: { rev: -1, notes: [] }, loaded: false, getting: false, list: { el: null, sig: '', bin: false, ask: null } }; // bin: « Supprimés » unfolded
const piWins = new Map(); // window id -> {edit: null | {mt}, sig}
WIN_KINDS.note = { // no pfx: closeWin must not take an id for a note; n: and nd: are refused to the modules by MOD_RESERVED
  title: i18n.t('ui.pi_kicker_court'), icon: 'note', name: (w) => (w.draft ? i18n.t('ui.pi_nouveau') : piTitle(piNote(w.note))),
  restore: (id, w) => { if (w.draft || !w.note) winForget(id); else openNoteWin(w.note, true); }, // draft never created: forgotten; missing note: closed at the 1st read (piSync)
  close: (id) => { piWins.delete(id); },
};
const piNote = (nid) => pi.srv.notes.find((n) => n.id === nid && !n.gone) || null;
const piLive = () => pi.srv.notes.filter((n) => !n.gone).sort((a, b) => b.mt - a.mt);
const piTitle = (n) => n?.title || String(n?.body || '').split('\n').map((l) => l.replace(/^[\s#>*`~-]+/, '').trim()).find(Boolean) || i18n.t('ui.pi_sans_titre');
const piCmds = (body) => Math.floor(String(body || '').split('\n').filter((l) => /^\s{0,3}(`{3,}|~{3,})/.test(l)).length / 2); // fenced blocks
const piCount = (n) => { const k = piCmds(n?.body); return k ? (i18n.many(k) ? i18n.t('ui.pi_n_commandes', k) : i18n.t('ui.pi_n_commande', k)) : i18n.t('ui.pi_texte'); };
const piWho = (w) => (w === 'producer' ? i18n.t('html.producer') : i18n.t('ui.pi_toi'));
const piDate = (ms) => { const d = new Date(ms); return isNaN(d) ? '' : d.toLocaleString(i18n.locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
const piMeta = (n) => piWho(n.by) + ' · ' + piDate(n.at) + (n.mt !== n.at ? ' — ' + i18n.t('ui.pi_modifie_par', piWho(n.mby), piDate(n.mt)) : '');
const piEditing = (id) => !!piWins.get(id)?.edit;
async function piFetch() {
  if (pi.getting) return;
  pi.getting = true;
  try {
    const r = await fetch('/api/postits', { cache: 'no-store' });
    if (r.ok) { const j = await r.json(); if (j.rev >= pi.srv.rev) piSet(j); }
  } catch (e) { /* unreachable: re-read at the next postits_rev */ } finally { pi.getting = false; }
}
// Called on every /api/state: another PC or the Producer changed the post-its → re-read
function piPoll() { if (D.postits_rev != null && D.postits_rev !== pi.srv.rev) piFetch(); }
function piSet(j) { pi.srv = { rev: j.rev, notes: j.notes || [] }; pi.loaded = true; piSync(); }
// Open notes follow the server (never while the Director edits them); deleted elsewhere: closed
function piSync() {
  for (const id of [...objs.keys()]) {
    const w = wins[id]; if (w?.type !== 'note' || w.draft) continue;
    if (!piNote(w.note)) { if (!piEditing(id)) closeWin(id); continue; }
    renderNoteWin(id);
  }
  renderPiList();
  for (const id of objs.keys()) if (id.startsWith(MB_PFX)) renderMBox(id); // titles of the filed cards
  if (isPhone()) phRender();
}
async function piPost(ops) {
  const r = await fetch('/api/postits', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ ops }) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || String(r.status)), { status: r.status, note: j.note });
  piSet(j);
  return j;
}
const PI_EDIT_ICO = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>';
function piEl(id) {
  const el = document.createElement('section');
  el.className = 'dev obj win piwin';
  el.style.width = PI_W + 'px';
  el.innerHTML = `<div class="pi-paper"><div class="win-bar pi-bar">
    <div class="win-t"><div class="lbl pi-kick">${i18n.t('ui.pi_kicker')}</div><div class="win-name pi-title"></div></div>
    <button type="button" class="key win-btn pi-edit" title="${i18n.t('ui.pi_modifier')}" aria-label="${i18n.t('ui.pi_modifier')}">${PI_EDIT_ICO}</button>${MIN_BTN}
    <button type="button" class="key win-btn pi-more" aria-haspopup="menu" aria-expanded="false" title="${i18n.t('ui.pi_plus')}" aria-label="${i18n.t('ui.pi_plus')}">⋯</button>
    <button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.pi_fermer')}">×</button></div>
    <div class="pi-menu" role="menu" hidden><button type="button" role="menuitem" class="pi-del">${i18n.t('ui.pi_supprimer')}</button></div>
    <div class="pi-ask" role="alertdialog" hidden></div>
    <div class="pi-body win-md pi-md" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <form class="pi-form" hidden></form>
    <div class="pi-foot"></div>
    <div class="pi-face" role="button" tabindex="0" title="${i18n.t('ui.deplier')}"><b></b><small></small></div>
    <span class="pi-tape" aria-hidden="true"></span></div>`;
  world.appendChild(el);
  return el;
}
// nid: note id; at: map position (Undo of a deletion: back in its place)
function openNoteWin(nid, restore, auto, at) {
  const id = PI_PFX + nid;
  if (objs.has(id)) { if (isPhone()) { if (!auto) phOpen(id); return; } if (!auto) refocus(id); return; }
  const old = wins[id];
  wins[id] = { type: 'note', note: nid, min: old?.min || undefined, unseen: old?.unseen || undefined };
  piWins.set(id, { edit: null, sig: '' });
  const el = piEl(id);
  if (at && !pos[id]) pos[id] = at;
  register(id, el, () => winPlace(PI_W, PI_H));
  winEnter(id, restore, auto, false);
  arrived(id, auto, restore);
  if (!restore && !auto) phOpen(id);
  renderNoteWin(id);
}
function renderNoteWin(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st) return;
  el.classList.toggle('pi-editing', !!st.edit);
  if (st.edit) return; // never rewritten while the Director types
  const n = w.draft ? null : piNote(w.note);
  if (!n) { if (pi.loaded && !w.draft) el.querySelector('.pi-body').innerHTML = `<div class="win-msg">${i18n.t('ui.pi_introuvable')}</div>`; return; }
  const sig = `${n.mt}|${n.title}|${n.body.length}|${n.mby}`;
  if (st.sig === sig) return;
  st.sig = sig;
  const t = piTitle(n);
  setText(el.querySelector('.pi-title'), t);
  el.querySelector('.pi-body').innerHTML = n.body.trim() ? mdDoc(n.body) : `<div class="win-msg">${i18n.t('ui.pi_vide')}</div>`;
  setText(el.querySelector('.pi-foot'), piMeta(n));
  setText(el.querySelector('.pi-face b'), t);
  setText(el.querySelector('.pi-face small'), piCount(n));
  el.setAttribute('aria-label', i18n.t('ui.pi_aria', t));
}
// Edit mode: title + Markdown text, « Enregistrer » (the only orange key) / « Annuler »
function piEdit(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st || st.edit) return;
  const n = w.draft ? null : piNote(w.note);
  if (!w.draft && !n) return;
  st.edit = { mt: n ? n.mt : null };
  winMin(id, false);
  const f = el.querySelector('.pi-form');
  f.innerHTML = `<label class="sr" for="pi-t-${esc(id)}">${i18n.t('ui.pi_titre')}</label><input id="pi-t-${esc(id)}" class="pi-in-t" maxlength="120" autocomplete="off" placeholder="${i18n.t('ui.pi_titre')}">` +
    `<label class="sr" for="pi-b-${esc(id)}">${i18n.t('ui.pi_texte_md')}</label><textarea id="pi-b-${esc(id)}" class="pi-in-b" maxlength="20000" rows="12" spellcheck="false" placeholder="${i18n.t('ui.pi_texte_aide')}"></textarea>` +
    `<div class="pi-acts"><button type="button" class="key pi-cancel">${i18n.t('ui.annuler')}</button><button type="submit" class="key hot pi-save">${i18n.t('ui.pi_enregistrer')}</button></div>`;
  f.querySelector('.pi-in-t').value = n?.title || '';
  f.querySelector('.pi-in-b').value = n?.body || '';
  f.hidden = false;
  el.classList.add('pi-editing');
  el.querySelector('.pi-menu').hidden = true;
  (n?.title ? f.querySelector('.pi-in-b') : f.querySelector('.pi-in-t')).focus({ preventScroll: true });
}
function piEditEnd(id) {
  const el = objs.get(id), st = piWins.get(id); if (!el || !st) return;
  st.edit = null; st.sig = '';
  const f = el.querySelector('.pi-form'); f.hidden = true; f.innerHTML = '';
  renderNoteWin(id);
}
// Text typed and not saved (draft or edit): never thrown away without a confirmation
function piDirty(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st?.edit) return false;
  const n = w.draft ? null : piNote(w.note), f = el.querySelector('.pi-form');
  const t = f.querySelector('.pi-in-t')?.value ?? '', b = f.querySelector('.pi-in-b')?.value ?? '';
  return n ? t !== (n.title || '') || b !== (n.body || '') : !!(t.trim() || b.trim());
}
// Confirmation inside the note, under its band: question, « Non » (focused) / action. kind: 'del' | 'discard'
function piAsk(id, kind, onYes) {
  const el = objs.get(id); if (!el) return;
  const ask = el.querySelector('.pi-ask');
  winMin(id, false);
  el.querySelector('.pi-menu').hidden = true;
  const [q, d, yes] = kind === 'del' ? [i18n.t('ui.pi_suppr_q'), i18n.t('ui.pi_suppr_d'), i18n.t('ui.supprimer_3')]
    : [i18n.t('ui.pi_abandon_q'), i18n.t('ui.pi_abandon_d'), i18n.t('ui.pi_abandonner')];
  ask.innerHTML = `<b>${q}</b><small>${d}</small>` +
    `<span><button type="button" class="key pi-ask-no">${i18n.t('ui.non')}</button><button type="button" class="key pi-ask-yes">${yes}</button></span>`;
  ask.setAttribute('aria-label', q);
  ask.hidden = false;
  ask.onclick = (e) => {
    const b = e.target.closest('button'); if (!b) return;
    e.stopPropagation(); ask.hidden = true; ask.innerHTML = '';
    if (b.classList.contains('pi-ask-yes')) onYes();
  };
  ask.onkeydown = (e) => { if (e.key === 'Escape') { e.stopPropagation(); ask.hidden = true; ask.innerHTML = ''; } };
  ask.querySelector('.pi-ask-no').focus({ preventScroll: true });
}
// × : closes the window, the note stays (list « Pense-bêtes », toast « Rouvrir »); unsaved text: asked first
function piClose(id) {
  const w = wins[id]; if (!w) return;
  if (piDirty(id)) return piAsk(id, 'discard', () => piCloseNow(id));
  piCloseNow(id);
}
function piCloseNow(id) {
  const w = wins[id]; if (!w) return;
  if (isPhone() && phStack.at(-1) === id) phBack();
  if (w.draft) { closeWin(id); return; }
  const nid = w.note, at = pos[id] ? [...pos[id]] : null;
  closeWin(id);
  if (piNote(nid)) deskToast(i18n.t('ui.pi_ferme'), () => openNoteWin(nid, false, false, at), i18n.t('ui.pi_rouvrir'));
}
function piCancel(id, sure) {
  if (!sure && piDirty(id)) return piAsk(id, 'discard', () => piCancel(id, true));
  if (!wins[id]?.draft) return piEditEnd(id);
  if (isPhone() && phStack.at(-1) === id) phBack();
  closeWin(id);
}
async function piSave(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st?.edit) return;
  const f = el.querySelector('.pi-form'), btn = f.querySelector('.pi-save');
  const title = f.querySelector('.pi-in-t').value, body = f.querySelector('.pi-in-b').value;
  if (!title.trim() && !body.trim()) { toast(i18n.t('ui.pi_rien_a_enregistrer')); return; }
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    if (w.draft) {
      const j = await piPost([{ op: 'new', title, body, by: 'director' }]);
      const nid = j.ids?.[0], nw = PI_PFX + nid;
      if (!nid || !objs.has(id) || !winRename(id, nw, { note: nid, draft: undefined })) return;
      piWins.set(nw, st); piWins.delete(id);
      id = nw;
    } else {
      await piPost([{ op: 'edit', id: w.note, title, body, mt: st.edit.mt, by: 'director' }]);
    }
    piEditEnd(id);
    save();
  } catch (e) {
    if (e.status === 409) { if (e.note?.mt != null) st.edit.mt = e.note.mt; toast(i18n.t('ui.pi_conflit')); } // next « Enregistrer » overwrites
    else if (e.status === 404) toast(i18n.t('ui.pi_supprime_ailleurs'));
    else toast(i18n.t('ui.pi_err', e.message));
  } finally { btn.disabled = false; }
}
// Delete (⋯ menu, after piAsk): window closed, card taken out of its box, toast « Post-it supprimé · Annuler »; then
// « Supprimés » of the list (undel) until postits.GONE_KEEP
async function piDelete(id) {
  const w = wins[id]; if (!w) return;
  if (w.draft) return piCancel(id, true);
  const nid = w.note, at = pos[id] ? [...pos[id]] : null, box = mbWhere(id);
  if (isPhone() && phStack.at(-1) === id) phBack();
  closeWin(id);
  if (box) mbOp({ op: 'out', id: mbIdOf(box), key: id });
  try { await piPost([{ op: 'del', id: nid }]); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); openNoteWin(nid, false, false, at); return; }
  deskToast(i18n.t('ui.pi_supprime'), async () => {
    try { await piPost([{ op: 'undel', id: nid }]); openNoteWin(nid, false, false, at); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); }
  });
}
// Delete from the list (after its inline question): the open window of the note, if any, goes through piDelete
function piDeleteNote(nid) {
  const id = PI_PFX + nid;
  if (wins[id]) return piDelete(id);
  return piPost([{ op: 'del', id: nid }]).then(() => deskToast(i18n.t('ui.pi_supprime'), async () => {
    try { await piPost([{ op: 'undel', id: nid }]); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); }
  }), (e) => toast(i18n.t('ui.pi_err', e.message)));
}
// Create: draft at map point (x, y) (floor menu), or at the centre of the view (phone menu, list)
function piNew(x, y) {
  const id = PI_DRAFT + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  wins[id] = { type: 'note', draft: true };
  piWins.set(id, { edit: null, sig: '' });
  const el = piEl(id);
  setText(el.querySelector('.pi-title'), i18n.t('ui.pi_nouveau'));
  register(id, el, [Math.round(x / 20) * 20, Math.round(y / 20) * 20]);
  winEnter(id, false, false, false);
  phOpen(id);
  piEdit(id);
  return id;
}
function piNewAtView() {
  const [cx, cy] = worldAt(vp.clientWidth / 2, vp.clientHeight / 2);
  return piNew(...(isPhone() ? [cx, cy] : spotNear(PI_W, PI_H + 120, cx - PI_W / 2, cy - PI_H / 2, 40)));
}
// List of the post-its (phone menu « Pense-bêtes »; tool window pis): title, author · date; touch = the note
WIN_KINDS.pis = {
  id: PIS_ID, title: i18n.t('ui.pi_liste'), icon: 'note', tool: true, stay: true, memo: true,
  open: () => openPisWin(), restore: () => openPisWin(true),
  close: () => { pi.list.el = null; pi.list.sig = ''; },
  tile: { at: 70, show: () => D?.postits_rev != null },
};
function openPisWin(restore) {
  if (objs.has(PIS_ID)) { if (isPhone()) return phOpen(PIS_ID); winMin(PIS_ID, false); toFront(PIS_ID); if (!isVisible(PIS_ID)) centerOn(PIS_ID); return; }
  const old = wins[PIS_ID], w = memoSize(PIS_ID, 'w', 460), h = memoSize(PIS_ID, 'h', 560);
  wins[PIS_ID] = { type: 'pis', w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win wtool pislist';
  el.setAttribute('aria-label', i18n.t('ui.pi_liste'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.pis.icon)}
    <div class="win-t"><div class="win-name">${i18n.t('ui.pi_liste')}</div><div class="lbl pis-sub"></div></div>
    <button type="button" class="key win-btn pis-new">${i18n.t('ui.pi_nouveau_court')}</button>${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body pis-rows" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(PIS_ID, el, () => (restore ? null : memoPlace(PIS_ID, w, h)) || winPlace(w, h));
  winEnter(PIS_ID, restore, false);
  pi.list.el = el; pi.list.sig = '';
  if (!restore) phOpen(PIS_ID);
  queueMicrotask(renderPiList);
}
function renderPiList() {
  const el = pi.list.el; if (!el) return;
  const rows = piLive(), bin = pi.srv.notes.filter((n) => n.gone).sort((a, b) => b.gone - a.gone);
  if (pi.list.ask && !rows.some((n) => n.id === pi.list.ask)) pi.list.ask = null;
  const html = !pi.loaded ? `<div class="win-msg">${i18n.t('ui.chargement')}</div>` : (rows.length ? rows.map((n) => n.id === pi.list.ask
    ? `<div class="pis-item pis-ask" role="alertdialog" aria-label="${i18n.t('ui.pi_suppr_q')}"><span class="pis-t"><b>${i18n.t('ui.pi_suppr_q')}</b><small>${esc(piTitle(n))} — ${i18n.t('ui.pi_suppr_d')}</small></span>` +
      `<button type="button" class="key win-btn" data-pi-no>${i18n.t('ui.non')}</button><button type="button" class="key win-btn pis-yes" data-pi-yes="${esc(n.id)}">${i18n.t('ui.supprimer_3')}</button></div>`
    : `<div class="pis-item"><button type="button" class="pis-row" data-pi-open="${esc(n.id)}"><span class="pis-ico" aria-hidden="true"></span><span class="pis-t"><b>${esc(piTitle(n))}</b>` +
      `<small>${esc(piWho(n.by) + ' · ' + piDate(n.mt))}</small></span><span class="lbl pis-n">${esc(piCount(n))}</span></button>` +
      `<button type="button" class="pis-del" data-pi-del="${esc(n.id)}" aria-label="${i18n.t('ui.pi_supprimer_n', esc(piTitle(n)))}" title="${i18n.t('ui.pi_supprimer')}">${phSvg('trash', 20)}</button></div>`).join('')
    : `<div class="win-msg">${i18n.t('ui.pi_aucun')}</div>`) +
    (bin.length ? `<button type="button" class="pis-bin-t" data-pi-bin aria-expanded="${pi.list.bin}">${i18n.t('ui.pi_supprimes', bin.length)}</button>` +
      (pi.list.bin ? `<div class="pis-bin"><div class="lbl pis-bin-d">${i18n.t('ui.pi_supprimes_d')}</div>` + bin.map((n) =>
        `<div class="pis-row pis-gone"><span class="pis-t"><b>${esc(piTitle(n))}</b><small>${esc(i18n.t('ui.pi_supprime_le', piDate(n.gone)))}</small></span>` +
        `<button type="button" class="key win-btn" data-pi-undel="${esc(n.id)}">${i18n.t('ui.pi_restaurer')}</button></div>`).join('') + '</div>' : '') : '');
  setText(el.querySelector('.pis-sub'), rows.length ? (i18n.many(rows.length) ? i18n.t('ui.pi_n_notes', rows.length) : i18n.t('ui.pi_n_note', rows.length)) : '');
  if (html === pi.list.sig) return;
  pi.list.sig = html;
  el.querySelector('.pis-rows').innerHTML = html;
}

// Listeners of this file, added by app.js (same order as before among its own listeners)
function piInit() {
  // Clicks on a note: only its controls act (never the body: text selection, links, copy buttons keep their own behaviour)
  world.addEventListener('click', (e) => {
    const row = e.target.closest('.pislist [data-pi-open]'); if (row) { openNoteWin(row.dataset.piOpen); return; }
    if (e.target.closest('.pislist [data-pi-bin]')) { pi.list.bin = !pi.list.bin; renderPiList(); return; }
    const dl = e.target.closest('.pislist [data-pi-del]');
    if (dl) { pi.list.ask = dl.dataset.piDel; renderPiList(); pi.list.el.querySelector('[data-pi-no]')?.focus({ preventScroll: true }); return; }
    if (e.target.closest('.pislist [data-pi-no]')) { pi.list.ask = null; renderPiList(); return; }
    const yes = e.target.closest('.pislist [data-pi-yes]');
    if (yes) { pi.list.ask = null; renderPiList(); piDeleteNote(yes.dataset.piYes); return; }
    const un = e.target.closest('.pislist [data-pi-undel]');
    if (un) { un.disabled = true; piPost([{ op: 'undel', id: un.dataset.piUndel }]).then(() => toast(i18n.t('ui.pi_restaure')), (er) => { un.disabled = false; toast(i18n.t('ui.pi_err', er.message)); }); return; }
    if (e.target.closest('.pislist .pis-new')) { piNewAtView(); return; }
    const el = e.target.closest('.piwin'); if (!el) return;
    const id = el.dataset.obj;
    const b = e.target.closest('button'); if (!b || !el.contains(b)) return;
    const menu = el.querySelector('.pi-menu');
    if (b.classList.contains('pi-edit')) piEdit(id);
    else if (b.classList.contains('pi-more')) { menu.hidden = !menu.hidden; b.setAttribute('aria-expanded', String(!menu.hidden)); if (!menu.hidden) menu.querySelector('button').focus({ preventScroll: true }); }
    else if (b.classList.contains('pi-del')) { menu.hidden = true; piAsk(id, 'del', () => piDelete(id)); }
    else if (b.classList.contains('pi-cancel')) piCancel(id);
  });
  world.addEventListener('submit', (e) => { const f = e.target.closest('.pi-form'); if (!f) return; e.preventDefault(); piSave(f.closest('.piwin').dataset.obj); });
  world.addEventListener('keydown', (e) => {
    const el = e.target.closest?.('.piwin'); if (!el) return;
    if (e.target.closest('.pi-face') && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); winMin(el.dataset.obj, false); return; }
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.target.closest('.pi-form')) { e.preventDefault(); piSave(el.dataset.obj); return; }
    if (e.key === 'Enter' && !e.isComposing && e.target.matches('.pi-in-t')) { e.preventDefault(); el.querySelector('.pi-in-b').focus(); return; } // title: Enter goes to the text, never saves
    if (e.key === 'Escape' && !el.querySelector('.pi-menu').hidden) { e.stopPropagation(); el.querySelector('.pi-menu').hidden = true; }
  });
  // Folded square: a click unfolds it, a drag moves it. The mouse drag captures the pointer on #vp (setPointerCapture), so
  // the click is targeted at #vp: the face is found under the pointer, like the dblclick handler does
  world.addEventListener('pointerdown', (e) => { const f = e.target.closest?.('.pi-face'); if (f) f._at = [e.clientX, e.clientY]; }, true);
  vp.addEventListener('click', (e) => {
    const f = e.target.closest?.('.pi-face') || (e.target === vp ? document.elementFromPoint(e.clientX, e.clientY)?.closest('.pi-face') : null);
    if (!f) return;
    const at = f._at; f._at = null;
    if (at && Math.hypot(e.clientX - at[0], e.clientY - at[1]) > 4) return; // end of a drag
    const sel = getSelection(); if (!sel.isCollapsed && f.contains(sel.anchorNode)) return; // end of a text selection
    winMin(f.closest('.piwin').dataset.obj, false);
  });
  document.addEventListener('pointerdown', (e) => {
    for (const m of world.querySelectorAll('.pi-menu:not([hidden])')) if (!m.parentNode.contains(e.target) || !e.target.closest('.pi-menu,.pi-more')) { m.hidden = true; m.parentNode.querySelector('.pi-more')?.setAttribute('aria-expanded', 'false'); }
  }, { capture: true, passive: true });
}
